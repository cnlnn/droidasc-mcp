use crate::control_flow;
use crate::dataflow;
use crate::dex::{
    ClassDef, DexFile, EncodedAnnotation, EncodedField, EncodedMethod, EncodedValue,
};
use crate::error::{Error, Result};
use crate::graph::Graph;
use crate::ir::opcode::lower_method_with_resolved;
use crate::types::{
    class_access, descriptor_to_java, descriptor_to_java_enhanced, field_access, java_identifier,
    java_path, method_access,
};
use crate::writer::{
    escape_java_string, format_java_char, format_java_f32, format_java_f64, MemberKind,
    MemberReference, MethodWriter, SourceOutput,
};

mod contracts;
pub(crate) mod exact_calls;
pub use contracts::{InheritedContracts, PendingSam};
pub(crate) use contracts::{SamBody, virtual_callback};
use std::collections::HashSet;
use std::sync::{Arc, OnceLock};

/// Scoped to one immutable DEX directory entry. The expensive allocation
/// scan happens once, and only when a candidate's source is requested.
#[derive(Debug, Default)]
pub struct LocalAdapters {
    candidates: HashSet<String>,
    verified: OnceLock<Arc<HashSet<String>>>,
}

impl LocalAdapters {
    pub fn register(&mut self, name: String) {
        self.verified.take();
        self.candidates.insert(name);
    }

    pub fn contains(&self, name: &str) -> bool {
        self.candidates.contains(name)
    }
}

pub struct Decompiler<'a> {
    dex: DexFile<'a>,
    parents: crate::constructor::ParentIndex,
    project: Option<Arc<crate::constructor::ProjectConstructors>>,
    contracts: InheritedContracts,
    bridges: crate::value_bridge::Bridges,
    pub(crate) nested_root: Option<String>,
    closed_adapters: Arc<HashSet<String>>,
    include_metadata: bool,
    debug: bool,
}

impl<'a> Decompiler<'a> {
    pub fn parse(dex_bytes: &'a [u8]) -> Result<Self> {
        Ok(Self {
            dex: DexFile::parse(dex_bytes)?,
            project: None,
            nested_root: None,
            closed_adapters: Default::default(),
            parents: Default::default(),
            contracts: Default::default(),
            bridges: Default::default(),
            include_metadata: true,
            debug: false,
        })
    }

    pub fn parse_owned(dex_bytes: std::sync::Arc<[u8]>) -> Result<Decompiler<'static>> {
        Ok(Decompiler {
            dex: DexFile::parse_owned(dex_bytes)?,
            project: None,
            nested_root: None,
            closed_adapters: Default::default(),
            parents: Default::default(),
            contracts: Default::default(),
            bridges: Default::default(),
            include_metadata: true,
            debug: false,
        })
    }

    /// Disables DEX annotations in rendered source while retaining member-reference metadata.
    pub const fn without_metadata(mut self) -> Self {
        self.include_metadata = false;
        self
    }

    pub const fn with_debug(mut self, debug: bool) -> Self {
        self.debug = debug;
        self
    }

    pub fn dex(&self) -> &DexFile<'a> {
        &self.dex
    }

    pub fn with_project_constructors(mut self, index: Arc<crate::constructor::ProjectConstructors>) -> Self {
        self.project = Some(index);
        self
    }

    pub fn with_nested_classes(mut self, root: Option<&str>) -> Self {
        self.nested_root = root.map(str::to_owned);
        self
    }

    /// The APK directory has ruled out other DEX users of these adapter
    /// classes. A standalone DEX renderer does not assume this evidence.
    pub fn with_adapter_evidence(mut self, adapters: &LocalAdapters, single_dex: bool) -> Self {
        self.closed_adapters = adapters.verified.get_or_init(|| {
            self.verify_adapters(adapters.candidates.iter().map(String::as_str), single_dex)
        }).clone();
        self
    }

    fn verify_adapters<'s>(&self, local: impl Iterator<Item=&'s str>, single_dex: bool) -> Arc<HashSet<String>> {
        let mut verified: HashSet<String> = local
            .filter(|name| crate::lambda_body::can_check_adapter(&self.dex, name))
            .map(str::to_owned)
            .collect();
        if !verified.is_empty() {
            crate::lambda_body::verify_local_adapters(&self.dex, &mut verified, single_dex);
        }
        Arc::new(verified)
    }

    pub fn with_parent_evidence(mut self, parents: crate::constructor::ParentIndex) -> Self {
        self.parents = parents;
        self
    }

    pub fn with_inherited_contracts(mut self, contracts: InheritedContracts) -> Self {
        self.contracts = contracts;
        self
    }

    pub fn with_bridges(mut self, bridges:crate::value_bridge::Bridges)->Self {
        self.bridges=bridges;
        self
    }

    pub fn recovers_enum(&self,class:&ClassDef)->bool{
        crate::enum_source::Plan::recover(&self.dex,class).is_some()
    }

    pub fn decompile_class(&self, dalvik_class: &str) -> Result<Option<SourceOutput>> {
        let Some(class) = self.dex.class(dalvik_class) else {
            return Ok(None);
        };
        self.write_class(class).map(Some)
    }

    pub fn decompile_all(&self) -> Result<Vec<(String, SourceOutput)>> {
        self.dex
            .classes()
            .iter()
            .map(|class| {
                Ok((
                    self.dex.class_descriptor(class)?.to_owned(),
                    self.write_class(class)?,
                ))
            })
            .collect()
    }

    /// Decompile one scheduler-owned class range. APK pipeline workers use this
    /// primitive so every DEX shares one global class-worker pool rather than
    /// creating nested pools per DEX.
    pub(crate) fn decompile_class_indices_for_export<F>(
        &self,
        indices: &[usize],
        mut visit: F,
    ) -> Result<usize>
    where
        F: FnMut(&str, SourceOutput) -> Result<()>,
    {
        let all_classes = self.dex.classes();
        for &index in indices {
            let class = all_classes
                .get(index)
                .ok_or_else(|| Error::data(0, "APK class job has an invalid class index"))?;
            let descriptor = self.dex.class_descriptor(class)?;
            let output = self.write_class(class)?;
            visit(descriptor, output)?;
        }
        Ok(indices.len())
    }

    pub fn decompile_selected_parallel<P>(
        &self,
        thread_count: Option<usize>,
        predicate: P,
    ) -> Result<Vec<(String, SourceOutput)>>
    where
        P: Fn(&str) -> bool + Sync,
    {
        let classes = self.dex.classes();
        let mut selected = Vec::new();
        for (idx, class) in classes.iter().enumerate() {
            let descriptor = self.dex.class_descriptor(class)?;
            if predicate(descriptor) {
                selected.push(idx);
            }
        }
        let thread_count = thread_count.unwrap_or(1);
        if thread_count <= 1 || selected.len() <= 1 {
            return selected
                .into_iter()
                .map(|idx| {
                    let class = &classes[idx];
                    Ok((
                        self.dex.class_descriptor(class)?.to_owned(),
                        self.write_class(class)?,
                    ))
                })
                .collect();
        }
        let worker_count = thread_count.min(selected.len());
        let chunk_size = selected.len().div_ceil(worker_count);
        std::thread::scope(|scope| {
            let mut handles = Vec::with_capacity(worker_count);
            for chunk in selected.chunks(chunk_size) {
                handles.push(scope.spawn(move || {
                    chunk
                        .iter()
                        .map(|&idx| {
                            let class = &classes[idx];
                            Ok((
                                self.dex.class_descriptor(class)?.to_owned(),
                                self.write_class(class)?,
                            ))
                        })
                        .collect::<Result<Vec<_>>>()
                }));
            }
            let mut output = Vec::with_capacity(selected.len());
            for handle in handles {
                let chunk = handle
                    .join()
                    .map_err(|_| Error::data(0, "parallel decompiler worker panicked"))??;
                output.extend(chunk);
            }
            Ok(output)
        })
    }

    pub fn decompile_all_parallel(
        &self,
        thread_count: usize,
    ) -> Result<Vec<(String, SourceOutput)>> {
        let classes = self.dex.classes();
        if thread_count <= 1 || classes.len() <= 1 {
            return self.decompile_all();
        }

        let worker_count = thread_count.min(classes.len());
        let chunk_size = classes.len().div_ceil(worker_count);
        std::thread::scope(|scope| {
            let mut handles = Vec::with_capacity(worker_count);
            for chunk in classes.chunks(chunk_size) {
                handles.push(scope.spawn(move || {
                    chunk
                        .iter()
                        .map(|class| {
                            Ok((
                                self.dex.class_descriptor(class)?.to_owned(),
                                self.write_class(class)?,
                            ))
                        })
                        .collect::<Result<Vec<_>>>()
                }));
            }

            let mut output = Vec::with_capacity(classes.len());
            for handle in handles {
                let chunk = handle
                    .join()
                    .map_err(|_| Error::data(0, "parallel decompiler worker panicked"))??;
                output.extend(chunk);
            }
            Ok(output)
        })
    }

    fn write_class(&self, class: &ClassDef) -> Result<SourceOutput> {
        self.write_class_into(SourceOutput::default(), class, false, true)
    }

    /// A flat multi-class unit can contain callers of a package-level
    /// synthetic constructor, so it must retain the bridge on the root.
    pub fn render_unit_root(&self, class: &ClassDef) -> Result<SourceOutput> {
        self.write_class_into(SourceOutput::default(), class, false, false)
    }

    /// Additional physical classes share the primary class's package declaration.
    pub fn render_companion(&self, class: &ClassDef) -> Result<SourceOutput> {
        self.write_class_into(SourceOutput::default(), class, true, false)
    }

    fn write_class_into(
        &self,
        mut output: SourceOutput,
        class: &ClassDef,
        companion: bool,
        physical: bool,
    ) -> Result<SourceOutput> {
        let descriptor = self.dex.class_descriptor(class)?;
        let (package, name) = class_parts(descriptor);
        if !companion && !package.is_empty() {
            output.source.push_str("package ");
            output.source.push_str(&package);
            output.source.push_str(";\n");
        }

        let class_signature = if self.include_metadata {
            let class_anns = self.dex.class_annotations(class)?;
            self.extract_class_signature(&class_anns)
        } else {
            None
        };

        let interface = class.access_flags & 0x200 != 0;
        let access_flags = if interface {
            class.access_flags & !0x400
        } else {
            class.access_flags
        };
        let enumeration=crate::enum_source::Plan::recover(&self.dex,class);
        if class.access_flags & 0x4000 != 0 && enumeration.is_none() {
            output.source.push_str("/* DEX enum, lowered representation */\n");
        }
        let annotation = interface && class.access_flags & 0x2000 != 0;
        let visibility = if companion { !0x0f } else { u32::MAX };
        let flags=if enumeration.is_some(){access_flags & !0x10}else{access_flags};
        let mut modifiers = class_access(flags & !0x7000 & visibility);
        if annotation {
            for token in &mut modifiers {
                if token == "interface" { *token = "@interface".into(); }
            }
        }
        if !modifiers.is_empty() {
            output.source.push_str(&modifiers.join(" "));
            output.source.push(' ');
        }
        if enumeration.is_some(){
            output.source.push_str("enum ");
        }else if !interface {
            output.source.push_str("class ");
        }
        output.source.push_str(&name);
        if let Some((ref type_params, _, _)) = class_signature
            && !type_params.is_empty()
        {
            output.source.push('<');
            output.source.push_str(&type_params.join(", "));
            output.source.push('>');
        }

        if let Some(superclass) = self.dex.class_superclass(class)?
            && superclass != "Ljava/lang/Object;"
            && enumeration.is_none()
        {
            output.source.push_str(" extends ");
            if let Some((_, Some(ref generic_super), _)) = class_signature {
                output.source.push_str(generic_super);
            } else {
                output
                    .source
                    .push_str(&descriptor_to_java(superclass));
            }
        }
        let interfaces = self.dex.class_interfaces(class)?;
        if !annotation && !interfaces.is_empty() {
            output.source.push_str(if interface { " extends " } else { " implements " });
            for (index, interface) in interfaces.iter().enumerate() {
                if index != 0 {
                    output.source.push_str(", ");
                }
                if let Some((_, _, ref generic_ifaces)) = class_signature
                    && generic_ifaces.len() == interfaces.len()
                    && let Some(generic_iface) = generic_ifaces.get(index)
                {
                    output.source.push_str(generic_iface);
                } else {
                    output
                        .source
                        .push_str(&descriptor_to_java(interface));
                }
            }
        }
        output.source.push_str(" {\n");
        if let Some(plan)=&enumeration {
            plan.emit(descriptor,&mut output);
        }

        let mut synthetic_members = std::collections::HashSet::new();
        let field_annotations = if self.include_metadata {
            Some(self.dex.field_annotations(class)?)
        } else {
            None
        };
        // DEX static_values is positional. Zero/null may pad the table,
        // and trailing default values need not be encoded at all.
        let mut static_writes = std::collections::HashSet::new();
        let mut infer_defaults = class.access_flags & 0x200 == 0;
        if class.static_fields.iter().any(|f| match &f.initial_value {
            Some(v) => is_static_padding(v),
            None => f.access_flags & 0x18 == 0x18,
        }) {
            for m in &class.direct_methods {
                if self.dex.method(m.method_idx)?.name != "<clinit>" { continue; }
                let Some(ops) = self.dex.code(m).ok().flatten().and_then(|c| c.decode().ok()) else {
                    infer_defaults = false;
                    break;
                };
                for i in ops {
                    if matches!(i.opcode, 0x67..=0x6d)
                        && let crate::dex::instruction::Operands::RegisterIndex { index, .. } = i.operands
                    {
                        static_writes.insert(index);
                    }
                }
            }
        }
        let blank_finals = self.unwritten_finals(class).unwrap_or_default();
        for field in class.fields() {
            if enumeration.as_ref().is_some_and(|p|p.hidden_fields.contains(&field.field_idx)){
                continue;
            }
            if field.access_flags & 0x1000 != 0
                && let Ok(resolved) = self.dex.field(field.field_idx)
            {
                synthetic_members.insert((
                    MemberKind::Field,
                    resolved.class.to_owned(),
                    resolved.name.to_owned(),
                    resolved.ty.to_owned(),
                ));
            }
            let annotations = field_annotations
                .as_ref()
                .and_then(|annotations| annotations.get(&field.field_idx))
                .map(Vec::as_slice)
                .unwrap_or_default();
            let infer = if field.access_flags & 8 != 0 { infer_defaults }
                else { blank_finals.contains(&field.field_idx) };
            self.write_field(&mut output, field, annotations, static_writes.contains(&field.field_idx), infer)?;
        }
        if self.project.as_ref().is_some_and(|p|p.emit(descriptor,&name,&mut output.source)) {
            output.projections.insert("project_constructor");
        } else if self.include_metadata && class_signature.is_none()
            && let Some(parameters) = self.static_holder_parameters(class)
        {
            // Don't add a DEX reference for a Java-only constructor.
            let args: Vec<_> = (0..parameters.len()).map(|i| format!("p{i}")).collect();
            let formals: Vec<_> = parameters.iter().zip(&args)
                .map(|(ty, arg)| format!("{ty} {arg}")).collect();
            output.projections.insert("implicit_super");
            output.source.push_str("\n    // Java only: no DEX constructor; prevent an implicit super().\n");
            output.source.push_str(&format!(
                "    private {name}({}) {{\n        super({});\n    }}\n",
                formals.join(", "), args.join(", ")
            ));
        }
        let method_annotations = if self.include_metadata {
            Some(self.dex.method_annotations(class)?)
        } else {
            None
        };
        // A Java compiler regenerates covariant bridges. Keep the exact DEX
        // method accessible separately; Java cannot overload by return alone.
        let mut declarations = std::collections::HashSet::new();
        if class.methods().any(|m| m.access_flags & 0x1040 == 0x1040) {
            for method in class.methods().filter(|m| m.access_flags & 0x40 == 0) {
                let resolved = self.dex.method(method.method_idx)?;
                declarations.insert((resolved.name.to_owned(), resolved.parameter_type_indices.to_vec()));
            }
        }
        let mut exact = (physical && self.include_metadata && !annotation && self.nested_root.is_none())
            .then(exact_calls::ExactCalls::default);
        for method in class.methods() {
            if enumeration.as_ref().is_some_and(|p|p.hidden_methods.contains(&method.method_idx)){
                continue;
            }
            if self.include_metadata && method.access_flags == 0x1041
                && let Some((_, _, ifaces)) = &class_signature
                && interfaces.len() == ifaces.len()
                && contracts::comparable_bridge(&self.dex, class, method, ifaces).is_some()
            {
                continue;
            }
            if self.include_metadata && (physical || self.nested_root.is_some())
                && crate::access_bridge::marker::omit(&self.dex, class, method, self.nested_root.as_deref())
            {
                continue;
            }
            if (method.access_flags & 0x1040 != 0)
                && let Ok(resolved) = self.dex.method(method.method_idx)
            {
                synthetic_members.insert((
                    MemberKind::Method,
                     descriptor.to_owned(),
                    resolved.name.to_owned(),
                    resolved.descriptor.to_owned(),
                ));
                if method.access_flags & 0x1040 == 0x1040
                    && declarations.contains(&(resolved.name.to_owned(), resolved.parameter_type_indices.to_vec()))
                {
                    continue;
                }
            }
            let annotations = method_annotations
                .as_ref()
                .and_then(|annotations| annotations.get(&method.method_idx))
                .map(Vec::as_slice)
                .unwrap_or_default();
            let void_override = self.include_metadata
                && !declarations.is_empty()
                && self.void_override(class, method).unwrap_or(false);
            output = self.write_method(output, descriptor, &name, interface, enumeration.is_some(),method, annotations, void_override, exact.as_mut())?;
        }
        if self.include_metadata {
            let before = output.source.len();
            self.contracts.write_overrides(&self.dex, class, &mut output.source);
            if output.source.len() != before {
                output.projections.insert("erased_contract");
            }
            crate::singleton::restore(&self.dex, class, &mut output);
        }
        if let Some(exact) = exact {
            let before = output.source.len();
            exact.emit(&mut output.source);
            if output.source.len() != before {
                output.projections.insert("exact_calls");
            }
        }
        if !synthetic_members.is_empty() {
            for r in &mut output.member_references {
                if !r.synthetic
                    && synthetic_members.contains(&(
                        r.kind.clone(),
                        r.class.clone(),
                        r.name.clone(),
                        r.descriptor.clone(),
                    ))
                {
                    r.synthetic = true;
                }
            }
        }
        output.source.push_str("}\n");
        Ok(output)
    }

    // A shrinker can remove every constructor of a static holder. Java would
    // add a public no-arg constructor and call a nonexistent parent overload.
    // Forward only a unique, visible, non-generic constructor, never guessed
    // constants. Missing DEX evidence leaves the original class unchanged.
    fn static_holder_parameters(&self, class: &ClassDef) -> Option<Vec<String>> {
        if class.static_fields.is_empty() || !class.instance_fields.is_empty()
            || !class.virtual_methods.is_empty() || !class.interfaces.is_empty()
            || class.access_flags & !(0x01 | 0x10) != 0
        {
            return None;
        }
        for method in &class.direct_methods {
            if method.access_flags & 8 == 0 || self.dex.method(method.method_idx).ok()?.name == "<init>" {
                return None;
            }
        }
        let child = self.dex.class_descriptor(class).ok()?;
        let owner = self.dex.class_superclass(class).ok()??;
        if owner == child || owner == "Ljava/lang/Object;" || child.contains('$') || owner.contains('$') {
            return None;
        }
        let parent = self.dex.class(owner)?;
        let package = owner.rsplit_once('/').map(|p| p.0);
        let same_package = package == child.rsplit_once('/').map(|p| p.0);
        if parent.access_flags & !(0x01 | 0x400) != 0
            || (!same_package && parent.access_flags & 1 == 0)
            || self.extract_signature_string(&self.dex.class_annotations(parent).ok()?).is_some()
        {
            return None;
        }
        let mut only = None;
        for method in &parent.direct_methods {
            let m = self.dex.method(method.method_idx).ok()?;
            if m.name != "<init>" { continue; }
            let flags = method.access_flags;
            if flags & 2 != 0 || (!same_package && flags & 5 == 0) { continue; }
            if only.is_some() || flags & !(0x10000 | 5) != 0
                || m.class != owner || m.return_type != "V" || m.parameter_type_indices.is_empty()
            {
                return None;
            }
            for annotation in self.dex.method_annotations(parent).ok()?.get(&method.method_idx).into_iter().flatten() {
                if self.dex.type_descriptor(annotation.type_idx).ok()? != "Ldalvik/annotation/MethodParameters;" {
                    return None;
                }
            }
            only = Some(m);
        }
        only?.parameter_type_indices.iter().map(|&index| {
            let descriptor = self.dex.type_descriptor(index).ok()?;
            let base = descriptor.trim_start_matches('[');
            if base.starts_with('L') {
                if base.contains('$') { return None; }
                if !base.starts_with("Ljava/lang/") {
                    let referenced = self.dex.class(base)?;
                    if referenced.access_flags & 1 == 0
                        && child.rsplit_once('/').map(|p| p.0) != base.rsplit_once('/').map(|p| p.0)
                    {
                        return None;
                    }
                }
            } else if !matches!(base, "B" | "C" | "D" | "F" | "I" | "J" | "S" | "Z") {
                return None;
            }
            Some(descriptor_to_java_enhanced(descriptor))
        }).collect()
    }

    // A DEX instance field can retain its allocation-time zero value without
    // any iput. Java requires a definite assignment for a blank final. Scan
    // constructors first so ordinary classes need no full method scan.
    fn unwritten_finals(&self, class: &ClassDef) -> Option<std::collections::HashSet<u32>> {
        if class.access_flags & 0x4200 != 0
            || self.dex.class_superclass(class).ok()?? != "Ljava/lang/Object;" {
            return None;
        }
        let mut fields: std::collections::HashSet<_> = class.instance_fields.iter()
            .filter(|f| f.access_flags & 0x58 == 0x10 && f.initial_value.is_none())
            .map(|f| f.field_idx).collect();
        if fields.is_empty() { return None; }
        let mut constructor = false;
        for constructors in [true, false] {
            for m in class.methods() {
                if (self.dex.method(m.method_idx).ok()?.name == "<init>") != constructors { continue; }
                constructor |= constructors;
                if m.access_flags & 0x400 != 0 { continue; }
                for op in self.dex.code(m).ok()??.decode().ok()? {
                    if matches!(op.opcode, 0x59..=0x5f)
                        && let crate::dex::instruction::Operands::Registers2Index { index, .. } = op.operands
                    {
                        fields.remove(&index);
                        if fields.is_empty() { return None; }
                    }
                }
            }
            if !constructor { return None; }
        }
        Some(fields)
    }

    fn write_field(
        &self,
        output: &mut SourceOutput,
        field: &EncodedField,
        annotations: &[EncodedAnnotation],
        initialized_in_code: bool,
        infer_defaults: bool,
    ) -> Result<()> {
        let resolved = self.dex.field(field.field_idx)?;
        output.source.push_str("    ");
        let access = field_access(field.access_flags & !0x5000);
        if !access.is_empty() {
            output.source.push_str(&access.join(" "));
            output.source.push(' ');
        }
        if let Some(generic_ty) = self
            .include_metadata
            .then(|| self.extract_field_signature(annotations))
            .flatten()
        {
            output.source.push_str(&generic_ty);
        } else if self.include_metadata {
            output.source.push_str(&descriptor_to_java_enhanced(resolved.ty));
        } else {
            output.source.push_str(&descriptor_to_java(resolved.ty));
        }
        output.source.push(' ');
        let start = output.source.len();
        output.source.push_str(&java_identifier(resolved.name));
        let declaration = MemberReference {
            start,
            end: output.source.len(),
            kind: MemberKind::Field,
            class: resolved.class.to_owned(),
            name: resolved.name.to_owned(),
            descriptor: resolved.ty.to_owned(),
            declaration: true,
            synthetic: field.access_flags & 0x1000 != 0,
        };
        if let Some(value) = &field.initial_value
            && !(initialized_in_code && is_static_padding(value))
        {
            output.source.push_str(" = ");
            output.source.push_str(&self.encoded_value(value, resolved.ty)?);
        } else if infer_defaults && !initialized_in_code
            && let Some(value) = (if field.access_flags & 8 != 0 {
                implicit_static_default(field, resolved.ty)
            } else {
                allocation_default(resolved.ty)
            })
        {
            // A primitive constant initializer would let javac inline every
            // read, potentially skipping observable class initialization.
            output.source.push_str(if field.access_flags & 8 != 0 {
                ";\n    static { "
            } else {
                ";\n    { this."
            });
            let start = output.source.len();
            output.source.push_str(&java_identifier(resolved.name));
            output.member_references.push(declaration.clone());
            output.member_references.push(MemberReference {
                start, end: output.source.len(), declaration: false, ..declaration
            });
            output.source.push_str(&format!(" = {value}; }}\n"));
            return Ok(());
        }
        output.member_references.push(declaration);
        output.source.push_str(";\n");
        Ok(())
    }

    // DroidASC downstream: render only the exact declaration, not its siblings.
    pub fn render_method(&self, class: &ClassDef, method: &EncodedMethod) -> Result<SourceOutput> {
        let descriptor = self.dex.class_descriptor(class)?;
        let (_, name) = class_parts(descriptor);
        let annotations = self.dex.method_annotations(class)?;
        let values = annotations.get(&method.method_idx).map(Vec::as_slice).unwrap_or_default();
        self.write_method(SourceOutput::default(), descriptor, &name, class.access_flags & 0x200 != 0, false,method, values, false, None)
    }

    // Kotlin Nothing overriding Unit produces a non-returning Void body
    // plus a void bridge. Keeping the boxed return alone breaks the Java
    // override. Require exact forwarding and no caller expecting a value.
    fn void_override(&self, class: &ClassDef, body: &EncodedMethod) -> Option<bool> {
        use crate::dex::instruction::Operands;
        let target = self.dex.method(body.method_idx).ok()?;
        if target.return_type != "Ljava/lang/Void;"
            || class.access_flags & 0x10 == 0 || body.access_flags & 0x1049 != 1
        {
            return None;
        }
        let mut found = false;
        for method in class.methods() {
            let m = self.dex.method(method.method_idx).ok()?;
            let bridge = method.access_flags & 0x21569 == 0x1041
                && m.name == target.name && m.return_type == "V"
                && m.parameter_type_indices == target.parameter_type_indices;
            let Some(code) = self.dex.code(method).ok()? else {
                if bridge || body.method_idx == method.method_idx { return None; }
                continue;
            };
            let ops = code.decode().ok()?;
            if bridge {
                let [call, end] = ops.as_slice() else { return None };
                if found || !code.tries.is_empty() || end.opcode != 0x0e { return None; }
                let first = code.registers_size.checked_sub(code.ins_size)?;
                match (call.opcode, &call.operands) {
                    (0x6e, Operands::Invoke { index, registers, count })
                        if *index == body.method_idx && u16::from(*count) == code.ins_size
                            && registers.get(..usize::from(*count))?.iter().copied()
                                .eq(first..code.registers_size) => (),
                    (0x74, Operands::InvokeRange { index, start, count })
                        if *index == body.method_idx && *start == first
                            && u16::from(*count) == code.ins_size => (),
                    _ => return None,
                }
                found = true;
            } else if ops.iter().any(|op| {
                (method.method_idx == body.method_idx && matches!(op.opcode, 0x0e..=0x11))
                    || matches!(op.operands, Operands::Invoke { index, .. } |
                        Operands::InvokeRange { index, .. } if index == body.method_idx)
            }) {
                return None;
            }
        }
        Some(found)
    }

    fn write_method(
        &self,
        mut output: SourceOutput,
        class_descriptor: &str,
        class_name: &str,
        interface: bool,
        in_enum: bool,
        method: &EncodedMethod,
        annotations: &[EncodedAnnotation],
        void_override: bool,
        exact: Option<&mut exact_calls::ExactCalls>,
    ) -> Result<SourceOutput> {
        let resolved = self.dex.method(method.method_idx)?;
        if self.debug {
            eprintln!(
                "[radguard-debug] method {}->{}{}",
                class_descriptor,
                resolved.name,
                resolved.descriptor
            );
        }
        let return_type = resolved.return_type;
        let initializer = resolved.name == "<clinit>";
        let constructor = resolved.name == "<init>";
        let implicit = if in_enum && constructor {2} else {0};
        let mut flags = method.access_flags & !(0x1040 | 0x80 | 0x20000);
        if method.access_flags & 0x20000 != 0 {
            flags |= 0x20;
        }
        let access = method_access(flags);
        let modifiers: Vec<_> = access
            .iter()
            .filter(|value| value.as_str() != "constructor")
            .map(String::as_str)
            .collect();
        let mut exceptions = crate::recovery::declared_throws(&self.dex, annotations)?;
        for annotation in annotations {
            match self.dex.type_descriptor(annotation.type_idx)? {
                "Ldalvik/annotation/Signature;" => continue,
                "Ldalvik/annotation/MethodParameters;" => continue,
                "Ldalvik/annotation/Throws;" => continue,
                _ => {}
            }
            output.source.push_str("\n    ");
            output.source.push_str(&self.annotation(annotation)?);
        }
        output.source.push_str("\n    ");
        if !initializer && !modifiers.is_empty() {
            output.source.push_str(&modifiers.join(" "));
            output.source.push(' ');
        }
        if interface && method.code_off != 0 && flags & (0x2 | 0x8 | 0x400) == 0 {
            output.source.push_str("default ");
        }
        let generic_signature = if self.include_metadata {
            self.extract_method_signature(annotations, resolved.parameter_type_indices.len(), class_descriptor)
        } else {
            None
        };
        if self.contracts.rethrows(method.method_idx) {
            output.projections.insert("sam_throws");
            output.source.push_str("/* Java only: DEX throws Throwable; preserve identity on an erased SAM */ <E extends Throwable> ");
            exceptions = vec!["E".into()];
        }
        if let Some(sig) = &generic_signature {
            if !sig.type_params.is_empty() {
                output.source.push_str(&format!("<{}> ", sig.type_params.join(", ")));
            }
            if !sig.throws.is_empty() && sig.throws.len() == exceptions.len() {
                exceptions.clone_from(&sig.throws);
            }
        }
        if !constructor && !initializer {
            if void_override {
                output.source.push_str("void");
            } else if let Some(sig) = &generic_signature {
                output.source.push_str(&sig.result);
            } else {
                output.source.push_str(&descriptor_to_java(return_type));
            }
            output.source.push(' ');
        }
        let displayed_name = if initializer {
            "static"
        } else if constructor {
            class_name
        } else {
            resolved.name
        };
        let name_start = output.source.len();
        if constructor || initializer {
            output.source.push_str(displayed_name);
        } else {
            output.source.push_str(&java_identifier(displayed_name));
        }
        output.member_references.push(MemberReference {
            start: name_start,
            end: output.source.len(),
            kind: MemberKind::Method,
            class: class_descriptor.to_owned(),
            name: resolved.name.to_owned(),
            descriptor: resolved.descriptor.to_owned(),
            declaration: true,
            synthetic: method.access_flags & 0x1040 != 0,
        });

        let mut lowered =
            lower_method_with_resolved(&self.dex, method, resolved, self.include_metadata)?;
        if implicit!=0 {
            // Plan::recover proved the first instruction is Enum.<init>(name,ordinal).
            let block=lowered.as_mut().and_then(|m|m.blocks.first_mut())
                .ok_or_else(||Error::data(0,"missing enum constructor body"))?;
            if !matches!(block.statements.first(),Some(crate::ir::Statement::Assign{rhs:crate::ir::Value::Invoke(inv),..}) if inv.method.class=="Ljava/lang/Enum;" && inv.method.name=="<init>"){
                return Err(Error::data(0,"unexpected enum initializer"));
            }
            block.statements.remove(0);
        }
        let mut graph = lowered.map(Graph::from_lowered);
        let parameter_registers = graph
            .as_ref()
            .map(|graph| {
                let mut parameters: Vec<_> = graph
                    .variables
                    .parameter_ids()
                    .into_iter()
                    .filter(|variable| !graph.variables.is_this(*variable))
                    .collect();
                parameters.sort();
                parameters
            })
            .unwrap_or_default();
        if !initializer {
            output.source.push('(');
        }
        // Methods without code still have prototype parameters, but no registers.
        for (index, parameter_type_index) in resolved
            .parameter_type_indices
            .iter()
            .enumerate()
            .skip(implicit)
        {
            let parameter_type = self.dex.type_descriptor(*parameter_type_index)?;
            if index != implicit {
                output.source.push_str(", ");
            }
            let ty = generic_signature.as_ref()
                .and_then(|sig| sig.params.get(index).cloned())
                .unwrap_or_else(|| descriptor_to_java(parameter_type));
            if method.access_flags & 0x80 != 0
                && index + 1 == resolved.parameter_type_indices.len()
                && let Some(element) = ty.strip_suffix("[]")
            {
                output.source.push_str(element);
                output.source.push_str("...");
            } else {
                output.source.push_str(&ty);
            }
            output.source.push(' ');
            output.source.push('p');
            let name = parameter_registers.get(index).and_then(|parameter| {
                graph
                    .as_ref()
                    .and_then(|graph| graph.variables.name(*parameter))
            });
            if let Some(name) = name {
                output.source.push_str(name);
            } else {
                output.source.push_str(&index.to_string());
            }
        }
        if !initializer {
            output.source.push(')');
        }
        let nested_host = self.nested_root.as_deref() == Some(class_descriptor);
        if self.include_metadata && exceptions.is_empty() && resolved.name.starts_with("$r8$lambda$") {
            if !(nested_host && self.contracts.nested_bridge(&self.dex, method)) {
                exceptions = crate::lambda_body::bridge_exceptions(&self.dex, method).unwrap_or_default();
            }
        } else if self.include_metadata && exceptions.is_empty() && resolved.name == "call"
            && let Some(host) = self.nested_root.as_deref()
            && let Some(checked) = contracts::callable_exception(&self.dex, host, method)
        {
            exceptions = checked;
        }
        if self.include_metadata && !exceptions.is_empty()
            && (contracts::project_throws(&self.dex, method, &exceptions)
                || (nested_host && exceptions.as_slice() == ["Throwable"]
                    && self.contracts.nested_target(method.method_idx)))
        {
            output.source.push_str(" /* DEX throws ");
            output.source.push_str(&exceptions.join(", "));
            output.source.push_str("; Java interface declares none */");
        } else if !exceptions.is_empty() {
            output.source.push_str(" throws ");
            output.source.push_str(&exceptions.join(", "));
        }

        let Some(graph) = graph.as_mut() else {
            output.source.push_str(";\n");
            return Ok(output);
        };
        if self.debug {
            graph.debug_dump("lowered");
        }
        if self.include_metadata {
            if self.project.as_ref().is_some_and(|p|p.recover(graph)) {
                output.projections.insert("project_constructor");
            }
            dataflow::optimize_for_decompilation_enhanced(graph, return_type);
            crate::value_bridge::class_name::recover(&self.dex, class_descriptor, graph);
            crate::lambda_body::recover_local_callbacks(&self.dex,class_descriptor,method.method_idx,graph);
            if !constructor && !initializer && method.access_flags & 8 == 0 {
                crate::lambda_body::recover(&self.dex, class_descriptor, graph,
                    self.closed_adapters.contains(class_descriptor));
            }
        } else {
            dataflow::optimize_for_decompilation(graph);
        }
        // Once catch dominators are wrapped, disjoint protected cases may
        // already have been merged into one (incorrect) enclosing try.
        let dispatch = (self.include_metadata && !initializer && !constructor)
            .then(|| crate::writer::DispatchPlan::analyze(graph)).flatten();
        if dispatch.is_none() {
            graph.split_condition_nodes();
            graph.simplify();
            graph.compute_rpo();
        }
        if self.debug {
            graph.debug_dump("after-dataflow-and-simplify");
        }
        if dispatch.is_some() {
            if self.debug { eprintln!("[radguard-debug] disjoint dispatch handlers"); }
        } else if self.debug {
            control_flow::identify_structures_debug(graph);
            graph.debug_dump("after-structure");
        } else {
            control_flow::identify_structures(graph);
        }
        Ok(
            MethodWriter::new_moving_conditions(
                graph,
                class_descriptor,
                constructor,
                output,
                self.debug,
                self.include_metadata,
            )
            .with_dex(&self.dex,method.method_idx,&self.parents,&self.bridges)
            .with_contracts(&self.contracts)
            .with_closed_adapters(&self.closed_adapters)
            .with_exact_calls(exact)
            .with_nested_root(self.nested_root.as_deref())
            .with_method_context(initializer, return_type, generic_signature.as_ref()
                .filter(|s| s.returns_variable)
                .map(|s| s.result.as_str()))
            .write_body_with_dispatch(dispatch),
        )
    }

    fn encoded_value(&self, value: &EncodedValue, field_type: &str) -> Result<String> {
        let rendered = match value {
            EncodedValue::Byte(value) => {
                if field_type == "B" {
                    signed_hex(i64::from(*value))
                } else {
                    value.to_string()
                }
            }
            EncodedValue::Short(value) => value.to_string(),
            EncodedValue::Char(value) => {
                if self.include_metadata && field_type == "C" {
                    format_java_char(*value)
                } else {
                    value.to_string()
                }
            }
            EncodedValue::Int(value) => value.to_string(),
            EncodedValue::Long(value) => {
                if self.include_metadata {
                    format!("{value}L")
                } else {
                    value.to_string()
                }
            }
            EncodedValue::Float(bits) => {
                let value = f32::from_bits(*bits);
                if self.include_metadata {
                    format_java_f32(value)
                } else {
                    value.to_string()
                }
            }
            EncodedValue::Double(bits) => {
                let value = f64::from_bits(*bits);
                if self.include_metadata {
                    format_java_f64(value)
                } else {
                    value.to_string()
                }
            }
            EncodedValue::String(index) => escape_java_string(self.dex.string(*index)?),
            EncodedValue::Type(index) => {
                format!("{}.class", descriptor_to_java(self.dex.type_descriptor(*index)?))
            }
            EncodedValue::Field(index) | EncodedValue::Enum(index) => {
                let field = self.dex.field(*index)?;
                format!("{}.{}", descriptor_to_java(field.class), java_identifier(field.name))
            }
            EncodedValue::Method(index) => {
                let method = self.dex.method(*index)?;
                format!("{}.{}", descriptor_to_java(method.class), java_identifier(method.name))
            }
            EncodedValue::MethodType(index) => self.dex.proto_descriptor(*index)?,
            EncodedValue::MethodHandle(index) => index.to_string(),
            EncodedValue::Array(values) => {
                let values = values
                    .iter()
                    .map(|value| self.encoded_value(value, field_type))
                    .collect::<Result<Vec<_>>>()?;
                format!("{{{}}}", values.join(", "))
            }
            EncodedValue::Annotation(annotation) => {
                let name = descriptor_to_java(self.dex.type_descriptor(annotation.type_idx)?);
                let mut elements = Vec::with_capacity(annotation.elements.len());
                for element in &annotation.elements {
                    elements.push(format!(
                        "{}={}",
                        self.dex.string(element.name_idx)?,
                        self.encoded_value(&element.value, field_type)?
                    ));
                }
                if elements.is_empty() {
                    format!("@{name}")
                } else {
                    format!("@{name}({})", elements.join(", "))
                }
            }
            EncodedValue::Null if field_type == "Ljava/lang/String;" && !self.include_metadata => {
                "\"\"".to_owned()
            }
            EncodedValue::Null => {
                if self.include_metadata {
                    "null".to_owned()
                } else {
                    "None".to_owned()
                }
            }
            EncodedValue::Boolean(value) => {
                if self.include_metadata {
                    if *value {
                        "true".to_owned()
                    } else {
                        "false".to_owned()
                    }
                } else if *value {
                    "True".to_owned()
                } else {
                    "False".to_owned()
                }
            }
        };
        Ok(rendered)
    }

    fn annotation(&self, annotation: &EncodedAnnotation) -> Result<String> {
        let name = annotation_type_name(self.dex.type_descriptor(annotation.type_idx)?);
        if annotation.elements.is_empty() {
            return Ok(format!("@{name}"));
        }
        let mut elements = Vec::with_capacity(annotation.elements.len());
        for element in &annotation.elements {
            elements.push(format!(
                "{}={}",
                self.dex.string(element.name_idx)?,
                self.annotation_value(&element.value)?
            ));
        }
        Ok(format!("@{name}({})", elements.join(", ")))
    }

    fn annotation_value(&self, value: &EncodedValue) -> Result<String> {
        Ok(match value {
            EncodedValue::String(index) => escape_java_string(self.dex.string(*index)?),
            EncodedValue::Type(index) => format!(
                "{}.class",
                annotation_type_name(self.dex.type_descriptor(*index)?)
            ),
            EncodedValue::Array(values) => {
                let values = values
                    .iter()
                    .map(|value| self.annotation_value(value))
                    .collect::<Result<Vec<_>>>()?;
                format!("{{{}}}", values.join(", "))
            }
            EncodedValue::Annotation(annotation) => self.annotation(annotation)?,
            EncodedValue::Boolean(value) => {
                if *value {
                    "true".to_owned()
                } else {
                    "false".to_owned()
                }
            }
            EncodedValue::Null => "null".to_owned(),
            _ => self.encoded_value(value, "")?,
        })
    }

    fn extract_signature_string(&self, annotations: &[EncodedAnnotation]) -> Option<String> {
        Self::signature_string(&self.dex, annotations)
    }

    pub fn signature_string(dex: &DexFile<'_>, annotations: &[EncodedAnnotation]) -> Option<String> {
        for annotation in annotations {
            let ty = dex.type_descriptor(annotation.type_idx).ok()?;
            if ty != "Ldalvik/annotation/Signature;" {
                continue;
            }
            for element in &annotation.elements {
                if dex.string(element.name_idx).ok()? != "value" {
                    continue;
                }
                let EncodedValue::Array(values) = &element.value else {
                    continue;
                };
                let mut combined = String::new();
                for val in values {
                    let EncodedValue::String(idx) = val else {
                        return None;
                    };
                    combined.push_str(dex.string(*idx).ok()?);
                }
                return Some(combined);
            }
        }
        None
    }

    fn extract_method_signature(
        &self,
        annotations: &[EncodedAnnotation],
        expected_params: usize,
        owner: &str,
    ) -> Option<MethodSignature> {
        let combined = self.extract_signature_string(annotations)?;
        let signature = parse_dalvik_method_signature(&combined)?;
        // An anonymous class lowered outside its enclosing generic method
        // cannot name that method's type variables. Use the DEX prototype
        // rather than inventing an unbound T in this Java declaration.
        if !signature.direct_variables.is_empty() {
            let class = self.dex.class(owner)?;
            let annotations = self.dex.class_annotations(class).ok()?;
            let class_params = self.extract_class_signature(&annotations)
                .map(|s|s.0).unwrap_or_default();
            if !signature.direct_variables.iter().all(|var|
                signature.type_params.iter().chain(&class_params)
                    .any(|p| p.split_whitespace().next() == Some(var.as_str()))) {
                return None;
            }
        }
        (signature.params.len() == expected_params).then_some(signature)
    }

    fn extract_field_signature(&self, annotations: &[EncodedAnnotation]) -> Option<String> {
        let combined = self.extract_signature_string(annotations)?;
        let mut chars = combined.chars().peekable();
        parse_signature_type(&mut chars)
    }

    fn extract_class_signature(
        &self,
        annotations: &[EncodedAnnotation],
    ) -> Option<(Vec<String>, Option<String>, Vec<String>)> {
        let combined = self.extract_signature_string(annotations)?;
        parse_dalvik_class_signature(&combined)
    }
}

fn parse_type_parameters(
    chars: &mut std::iter::Peekable<std::str::Chars<'_>>,
) -> Option<Vec<String>> {
    if chars.peek() != Some(&'<') {
        return Some(Vec::new());
    }
    chars.next();
    let mut params = Vec::new();
    while chars.peek().is_some_and(|&c| c != '>') {
        let mut ident = String::new();
        while let Some(&c) = chars.peek() {
            if c == ':' || c == '>' {
                break;
            }
            ident.push(c);
            chars.next();
        }
        if ident.is_empty() {
            return None;
        }
        let mut bounds = Vec::new();
        while chars.peek() == Some(&':') {
            chars.next();
            if chars.peek() == Some(&':') || chars.peek() == Some(&'>') {
                continue;
            }
            let bound = parse_signature_type(chars)?;
            if bound != "Object" && bound != "java.lang.Object" {
                bounds.push(bound);
            }
        }
        if bounds.is_empty() {
            params.push(ident);
        } else {
            params.push(format!("{ident} extends {}", bounds.join(" & ")));
        }
    }
    if chars.next() != Some('>') {
        return None;
    }
    Some(params)
}

fn parse_dalvik_class_signature(
    sig: &str,
) -> Option<(Vec<String>, Option<String>, Vec<String>)> {
    let mut chars = sig.chars().peekable();
    let type_params = parse_type_parameters(&mut chars)?;
    let super_ty = parse_signature_type(&mut chars)?;
    let super_ty = (super_ty != "Object" && super_ty != "java.lang.Object").then_some(super_ty);
    let mut interfaces = Vec::new();
    while chars.peek().is_some() {
        interfaces.push(parse_signature_type(&mut chars)?);
    }
    Some((type_params, super_ty, interfaces))
}

struct MethodSignature {
    type_params: Vec<String>,
    direct_variables: Vec<String>,
    params: Vec<String>,
    result: String,
    returns_variable: bool,
    throws: Vec<String>,
}

fn parse_dalvik_method_signature(sig: &str) -> Option<MethodSignature> {
    let mut chars = sig.chars().peekable();
    let type_params = parse_type_parameters(&mut chars)?;
    if chars.next() != Some('(') {
        return None;
    }
    let mut params = Vec::new();
    let mut direct_variables = Vec::new();
    while chars.peek().is_some_and(|&c| c != ')') {
        let variable = chars.clone().find(|&c| c != '[') == Some('T');
        let ty = parse_signature_type(&mut chars)?;
        if variable { direct_variables.push(ty.trim_end_matches("[]").to_string()); }
        params.push(ty);
    }
    if chars.next() != Some(')') {
        return None;
    }
    let returns_variable = chars.clone().find(|&c| c != '[') == Some('T');
    let result = parse_signature_type(&mut chars)?;
    if returns_variable {direct_variables.push(result.trim_end_matches("[]").to_string());}
    let mut throws = Vec::new();
    while let Some(marker) = chars.next() {
        if marker != '^' || !matches!(chars.peek(), Some('T' | 'L')) {
            return None;
        }
        throws.push(parse_signature_type(&mut chars)?);
    }
    Some(MethodSignature { type_params, direct_variables, params, result, returns_variable, throws })
}

fn parse_signature_type(chars: &mut std::iter::Peekable<std::str::Chars<'_>>) -> Option<String> {
    match chars.next()? {
        'V' => Some("void".to_owned()),
        'Z' => Some("boolean".to_owned()),
        'B' => Some("byte".to_owned()),
        'S' => Some("short".to_owned()),
        'C' => Some("char".to_owned()),
        'I' => Some("int".to_owned()),
        'J' => Some("long".to_owned()),
        'F' => Some("float".to_owned()),
        'D' => Some("double".to_owned()),
        '[' => {
            let elem = parse_signature_type(chars)?;
            Some(format!("{elem}[]"))
        }
        'T' => {
            let mut name = String::new();
            for ch in chars.by_ref() {
                if ch == ';' {
                    return (!name.is_empty()).then_some(name);
                }
                name.push(ch);
            }
            None
        }
        'L' => {
            let mut rendered = String::new();
            loop {
                let mut segment = String::new();
                while !matches!(chars.peek()?, ';' | '.' | '<') {
                    segment.push(chars.next()?);
                }
                if segment.is_empty() {
                    return None;
                }
                if rendered.is_empty() {
                    rendered = descriptor_to_java_enhanced(&format!("L{segment};"));
                } else {
                    rendered.push('.');
                    rendered.push_str(&java_identifier(&segment));
                }
                if chars.next_if_eq(&'<').is_some() {
                    let mut args = vec![parse_signature_type_argument(chars)?];
                    while chars.next_if_eq(&'>').is_none() {
                        args.push(parse_signature_type_argument(chars)?);
                    }
                    rendered.push_str(&format!("<{}>", args.join(", ")));
                }
                match chars.next()? {
                    ';' => return Some(rendered),
                    '.' => continue,
                    _ => return None,
                }
            }
        }
        _ => None,
    }
}

fn parse_signature_type_argument(
    chars: &mut std::iter::Peekable<std::str::Chars<'_>>,
) -> Option<String> {
    match chars.peek()? {
        '*' => {
            chars.next();
            Some("?".to_owned())
        }
        '+' => {
            chars.next();
            let bound = parse_signature_type(chars)?;
            Some(format!("? extends {bound}"))
        }
        '-' => {
            chars.next();
            let bound = parse_signature_type(chars)?;
            Some(format!("? super {bound}"))
        }
        _ => parse_signature_type(chars),
    }
}

fn is_static_padding(value: &EncodedValue) -> bool {
    matches!(value, EncodedValue::Boolean(false) | EncodedValue::Null |
        EncodedValue::Byte(0) | EncodedValue::Short(0) | EncodedValue::Char(0) |
        EncodedValue::Int(0) | EncodedValue::Long(0) | EncodedValue::Float(0) |
        EncodedValue::Double(0))
}

fn implicit_static_default(field: &EncodedField, ty: &str) -> Option<&'static str> {
    if field.access_flags & 0x18 != 0x18 || field.initial_value.is_some() {
        return None;
    }
    allocation_default(ty)
}

fn allocation_default(ty: &str) -> Option<&'static str> {
    match ty {
        "Z" => Some("false"),
        "C" | "B" | "S" | "I" => Some("0"),
        "J" => Some("0L"),
        "F" => Some("0.0f"),
        "D" => Some("0.0d"),
        _ if ty.starts_with(['L', '[']) => Some("null"),
        _ => None,
    }
}

#[cfg(test)]
#[test]
fn omitted_static_final_defaults() {
    let mut field = EncodedField { field_idx: 1, access_flags: 0x19, initial_value: None };
    assert_eq!(implicit_static_default(&field, "I"), Some("0"));
    assert_eq!(implicit_static_default(&field, "Z"), Some("false"));
    assert_eq!(implicit_static_default(&field, "[I"), Some("null"));
    field.access_flags = 0x11;
    assert_eq!(implicit_static_default(&field, "I"), None);
    field.access_flags = 0x19;
    field.initial_value = Some(EncodedValue::Int(11));
    assert_eq!(implicit_static_default(&field, "I"), None);
    assert!(is_static_padding(&EncodedValue::Float(0)));
    assert!(!is_static_padding(&EncodedValue::Float((-0.0f32).to_bits())));
}

pub fn decompile_dex_bytes(
    dex_bytes: &[u8],
    dalvik_class_fmt: &str,
) -> Result<SourceOutput> {
    let decompiler = Decompiler::parse(dex_bytes)?;
    Ok(match decompiler.decompile_class(dalvik_class_fmt)? {
        Some(output) => output,
        None => SourceOutput {
            projections: Default::default(),
            source: format!(
                "Error: Class {dalvik_class_fmt} not found in the reconstructed DEX."
            ),
            member_references: Vec::new(),
        },
    })
}

#[cfg(test)]
mod signature_tests {
    use super::parse_dalvik_method_signature;
    use crate::types::descriptor_to_java_enhanced as render;

    #[test]
    fn nested_generic_returns_and_throws() {
        let sig = parse_dalvik_method_signature(concat!(
            "<T:Ljava/lang/Object;E:Ljava/lang/Exception;>",
            "(Lp/Outer<TT;>.Inner<Ljava/lang/Number;>;)[TT;^TE;^Ljava/io/IOException;"
        )).unwrap();
        assert_eq!(sig.params, ["p.Outer<T>.Inner<Number>"]);
        assert_eq!(sig.result, "T[]");
        assert!(sig.returns_variable);
        assert_eq!(sig.throws, ["E", "java.io.IOException"]);
    }

    #[test]
    fn malformed_suffix_is_not_partially_rendered() {
        for bad in ["()V^I", "()V^", "(Lx/Y<>;)V", "()Lx/A..B;", "()TT;extra"] {
            assert!(parse_dalvik_method_signature(bad).is_none(), "{bad}");
        }
    }

    #[test]
    fn platform_types_do_not_change_app_companion_names() {
        assert_eq!(render("Ljava/util/Map$Entry;"), "java.util.Map.Entry");
        assert_eq!(render("[Landroid/view/View$OnClickListener;"), "android.view.View.OnClickListener[]");
        assert_eq!(render("Lsample/Outer$Entry;"), "sample.Outer$Entry");
        assert_eq!(render("Lsample/Outer$1;"), "sample.Outer$1");
    }
}

fn class_parts(descriptor: &str) -> (String, String) {
    let body = descriptor
        .strip_prefix('L')
        .and_then(|value| value.strip_suffix(';'))
        .unwrap_or(descriptor);
    if let Some((package, name)) = body.rsplit_once('/') {
        (java_path(package), java_identifier(name).into_owned())
    } else {
        (crate::types::unnamed_package().to_owned(), java_identifier(body).into_owned())
    }
}

fn signed_hex(value: i64) -> String {
    if value < 0 {
        format!("-0x{:x}", value.unsigned_abs())
    } else {
        format!("0x{value:x}")
    }
}

fn annotation_type_name(descriptor: &str) -> String {
    // No import list is emitted. Annotation names and class literals need
    // the same package and binary-name rules as ordinary type references.
    descriptor_to_java_enhanced(descriptor)
}

#[cfg(test)]
mod annotation_names {
    use super::annotation_type_name;
    #[test]
    fn qualified_names_and_class_literals() {
        assert_eq!(annotation_type_name("Landroid/annotation/SuppressLint;"), "android.annotation.SuppressLint");
        assert_eq!(annotation_type_name("[Ljava/util/Map$Entry;"), "java.util.Map.Entry[]");
        assert_eq!(annotation_type_name("Ldemo/Owner$Tag;"), "demo.Owner$Tag");
        assert_eq!(annotation_type_name("I"), "int");
    }
}
