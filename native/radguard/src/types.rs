pub const ACCESS_ORDER: [u32; 17] = [
    0x1, 0x4, 0x2, 0x400, 0x8, 0x10, 0x80, 0x40, 0x20, 0x100, 0x800, 0x200, 0x1000,
    0x2000, 0x4000, 0x10000, 0x20000,
];

// D8/R8 and Kotlin use names such as "$-CC" and "read-abc" which cannot
// appear as Java identifiers. Only escape at the source boundary. Reserve
// our prefix and encode literal dollars too so distinct DEX names stay distinct.
pub fn java_identifier(name: &str) -> std::borrow::Cow<'_, str> {
    use std::borrow::Cow;
    use std::fmt::Write;
    let keyword = matches!(name, "abstract"|"assert"|"boolean"|"break"|"byte"|"case"|"catch"|
        "char"|"class"|"const"|"continue"|"default"|"do"|"double"|"else"|"enum"|"extends"|
        "final"|"finally"|"float"|"for"|"goto"|"if"|"implements"|"import"|"instanceof"|
        "int"|"interface"|"long"|"native"|"new"|"package"|"private"|"protected"|"public"|
        "return"|"short"|"static"|"strictfp"|"super"|"switch"|"synchronized"|"this"|
        "throw"|"throws"|"transient"|"try"|"void"|"volatile"|"while"|"true"|"false"|"null"|
        "_"|"var"|"record"|"sealed"|"permits"|"yield");
    let valid = |c: char| c == '_' || c.is_alphabetic() || c.is_ascii_digit();
    if !keyword && !name.is_empty() && !name.starts_with("$dex$")
        && !name.starts_with(|c: char| c.is_ascii_digit())
        && name.chars().all(|c| c=='$' || valid(c)) {
        return Cow::Borrowed(name);
    }
    let mut rendered=String::from("$dex$");
    for c in name.chars() {
        if valid(c) { rendered.push(c); }
        else { write!(rendered,"${:x}$",c as u32).unwrap(); }
    }
    Cow::Owned(rendered)
}

pub fn java_path(path:&str)->String{
    path.split('/').map(java_identifier).collect::<Vec<_>>().join(".")
}

// Java cannot resolve unnamed-package types from a named package. The
// reserved identifier prefix keeps this namespace disjoint from DEX names.
pub const PROJECT_PACKAGE: &str = "$dex$unnamed";

thread_local! {
    static PROJECT_NAMES: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

// Only the synchronous Java printer changes spelling. DEX lookup keys,
// string literals and reference descriptors must keep the original bytes.
pub fn with_project_names<T>(render: impl FnOnce() -> T) -> T {
    struct Restore(bool);
    impl Drop for Restore {
        fn drop(&mut self) {
            PROJECT_NAMES.set(self.0);
        }
    }
    let _restore = Restore(PROJECT_NAMES.replace(true));
    render()
}

pub(crate) fn unnamed_package() -> &'static str {
    if PROJECT_NAMES.get() { PROJECT_PACKAGE } else { "" }
}

pub fn project_class_name(body: &str) -> String {
    if body.contains('/') {
        java_path(body)
    } else {
        format!("{PROJECT_PACKAGE}.{}", java_identifier(body))
    }
}

#[cfg(test)]
mod java_names {
    use super::*;

    #[test]
    fn project_names_are_scoped_and_disjoint() {
        assert_eq!(descriptor_to_java("La;"), "a");
        with_project_names(|| {
            assert_eq!(descriptor_to_java("[La;"), "$dex$unnamed.a[]");
            assert_eq!(descriptor_to_java("Lx/a;"), "x.a");
            assert_ne!(descriptor_to_java("L$dex$unnamed/a;"), "$dex$unnamed.a");
            assert_eq!(with_project_names(|| descriptor_to_java("La;")), "$dex$unnamed.a");
            assert_eq!(unnamed_package(), PROJECT_PACKAGE);
        });
        assert_eq!(unnamed_package(), "");
    }

    #[test]
    fn source_names_do_not_alias_valid_identifiers() {
        let raw = ["a-b", "a_b", "a$b", "$dex$a$2d$b", "class", "7", "normal", "café"];
        let names: std::collections::HashSet<_> = raw.iter().map(|s| java_identifier(s)).collect();
        assert_eq!(names.len(), raw.len());
        assert_eq!(java_identifier("café"), "café");
        assert_eq!(java_identifier("a$b"), "a$b");
        assert_eq!(java_identifier("class"), "$dex$class");
        let generated = descriptor_to_java("[Ldemo/-$$Lambda$outer-a;");
        assert!(generated.starts_with("demo.$dex$"));
        assert!(generated.ends_with("[]"));
        assert!(!generated.contains('-'));
    }
}

pub fn descriptor_to_java(descriptor: &str) -> String {
    descriptor_to_java_mode(descriptor, false)
}

pub fn descriptor_to_java_enhanced(descriptor: &str) -> String {
    descriptor_to_java_mode(descriptor, true)
}

fn descriptor_to_java_mode(descriptor: &str, enhanced: bool) -> String {
    if let Some(element) = descriptor.strip_prefix('[') {
        return format!("{}[]", descriptor_to_java_mode(element, enhanced));
    }
    match descriptor {
        "V" => "void".to_owned(),
        "Z" => "boolean".to_owned(),
        "B" => "byte".to_owned(),
        "S" => "short".to_owned(),
        "C" => "char".to_owned(),
        "I" => "int".to_owned(),
        "J" => "long".to_owned(),
        "F" => "float".to_owned(),
        "D" => "double".to_owned(),
        "O" => "Object".to_owned(),
        _ if descriptor.starts_with('L') && descriptor.ends_with(';') => {
            let body = &descriptor[1..descriptor.len() - 1];
            if !body.contains('/') && PROJECT_NAMES.get() {
                return project_class_name(body);
            }
            // Platform classes come from javac's class path; member types
            // require canonical names. Keep local DEX companion names binary.
            let class = if (body.starts_with("java/") || body.starts_with("javax/")
                || body.starts_with("android/")) && body.contains('$')
                && body.split('$').skip(1).all(|s| s.starts_with(|c: char| c.is_alphabetic() || c == '_'))
            {
                java_path(&body.replace('$', "/"))
            } else {
                java_path(body)
            };
            if enhanced {
                if let Some(rest) = class.strip_prefix("java.lang.")
                    && !rest.contains('.')
                {
                    rest.to_owned()
                } else {
                    class
                }
            } else {
                class
                    .strip_prefix("java.lang.")
                    .unwrap_or(&class)
                    .to_owned()
            }
        }
        _ => descriptor.to_owned(),
    }
}

pub fn split_method_descriptor(descriptor: &str) -> Option<(Vec<&str>, &str)> {
    // Class names may contain spaces.
    let (mut args,return_type)=descriptor.strip_prefix('(')?.split_once(')')?;
    if return_type.is_empty(){return None;}
    let mut parameters=Vec::new();
    while !args.is_empty(){
        let base=args.trim_start_matches('[');
        let width=match base.as_bytes().first()? {
            b'L'=>base.find(';')?+1,
            b'B'|b'C'|b'D'|b'F'|b'I'|b'J'|b'S'|b'Z'=>1,
            _=>return None,
        };
        let (parameter,rest)=args.split_at(args.len()-base.len()+width);
        parameters.push(parameter);
        args=rest;
    }
    Some((parameters, return_type))
}

pub fn class_access(flags: u32) -> Vec<String> {
    access(flags, AccessTarget::Class)
}

pub fn field_access(flags: u32) -> Vec<String> {
    access(flags, AccessTarget::Field)
}

pub fn method_access(flags: u32) -> Vec<String> {
    access(flags, AccessTarget::Method)
}

enum AccessTarget {
    Class,
    Field,
    Method,
}

fn access(flags: u32, target: AccessTarget) -> Vec<String> {
    ACCESS_ORDER
        .iter()
        .copied()
        .filter(|flag| flags & flag != 0)
        .map(|flag| {
            let name = match target {
                AccessTarget::Class => match flag {
                0x1 => "public",
                0x2 => "private",
                0x4 => "protected",
                0x8 => "static",
                0x10 => "final",
                0x200 => "interface",
                0x400 => "abstract",
                0x1000 => "synthetic",
                0x2000 => "annotation",
                0x4000 => "enum",
                    _ => return format!("unkn_{flag}"),
                },
                AccessTarget::Field => match flag {
                0x1 => "public",
                0x2 => "private",
                0x4 => "protected",
                0x8 => "static",
                0x10 => "final",
                0x40 => "volatile",
                0x80 => "transient",
                0x1000 => "synthetic",
                0x4000 => "enum",
                    _ => return format!("unkn_{flag}"),
                },
                AccessTarget::Method => match flag {
                0x1 => "public",
                0x2 => "private",
                0x4 => "protected",
                0x8 => "static",
                0x10 => "final",
                0x20 => "synchronized",
                0x40 => "bridge",
                0x80 => "varargs",
                0x100 => "native",
                0x400 => "abstract",
                0x800 => "strictfp",
                0x1000 => "synthetic",
                0x10000 => "constructor",
                0x20000 => "declared_synchronized",
                    _ => return format!("unkn_{flag}"),
                },
            };
            name.to_owned()
        })
        .collect()
}
