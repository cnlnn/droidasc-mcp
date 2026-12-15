.class public Lreview/Locations;
.super Ljava/lang/Object;

.method public static edits()I
    .registers 3
    const/4 v0, 0x1
    const/16 v1, 0x55
    const/4 v2, 0x2
    add-int v0, v0, v1
    xor-int v2, v2, v1
    return v0
.end method

.method public static edits(I)I
    .registers 1
    return p0
.end method

.method public static frame()V
    .registers 1
    return-void
.end method
