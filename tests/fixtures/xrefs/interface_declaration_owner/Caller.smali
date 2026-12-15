.class public Liface/Caller;
.super Ljava/lang/Object;
.implements Liface/Child;

.method public static call(Liface/Child;)I
    .registers 2
    invoke-interface {p0}, Liface/Child;->ping()I
    move-result v0
    return v0
.end method
