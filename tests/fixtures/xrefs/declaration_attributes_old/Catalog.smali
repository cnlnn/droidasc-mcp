.class public Lreview/Catalog;
.super Lfixture/BaseA;
.implements Lfixture/InterfaceA;

.annotation runtime Lfixture/Note;
    value = "catalog-old"
.end annotation

.field public static final amount:I = 0x1
.field public static empty:I = 0x0
.field private exposure:I
.field public qualified:I
    .annotation runtime Lfixture/Note;
        value = "visibility-only"
    .end annotation
.end field
.field public static stableRef:Ljava/lang/String; = "z_stable"
.field public removed:I

.method public static codeOnly()I
    .registers 1
    const/4 v0, 0x1
    return v0
.end method

.method public stableAnnotations()V
    .registers 1
    .annotation runtime Lfixture/Note;
        value = .subannotation Lfixture/Nested;
            values = {"a_stable", "z_stable"}
        .end subannotation
    .end annotation
    return-void
.end method

.method private update(II)V
    .registers 3
    .annotation runtime Lfixture/Note;
        value = "update-old"
    .end annotation
    .param p1
        .annotation runtime Lfixture/Note;
            value = "parameter"
        .end annotation
    .end param
    return-void
.end method
