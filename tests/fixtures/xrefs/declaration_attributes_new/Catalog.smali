.class public final Lreview/Catalog;
.super Lfixture/BaseB;
.implements Lfixture/InterfaceB;

.annotation runtime Lfixture/Note;
    value = "catalog-new"
.end annotation

.field public static final amount:I = 0x2
.field public static empty:I
.field public exposure:I
.field public qualified:I
    .annotation build Lfixture/Note;
        value = "visibility-only"
    .end annotation
.end field
.field public static pad:Ljava/lang/String; = "a_pad"
.field public static stableRef:Ljava/lang/String; = "z_stable"

.method public static codeOnly()I
    .registers 1
    const/4 v0, 0x2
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

.method public update(II)V
    .registers 3
    .annotation runtime Lfixture/Note;
        value = "update-new"
    .end annotation
    .param p2
        .annotation runtime Lfixture/Note;
            value = "parameter"
        .end annotation
    .end param
    return-void
.end method
