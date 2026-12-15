.class public abstract Lclassiface/Child;
.super Lclassiface/Base;
.implements Liface/Right;

.method public static call(Lclassiface/Child;)I
    .registers 2
    invoke-virtual {p0}, Lclassiface/Child;->ping()I
    move-result v0
    return v0
.end method
