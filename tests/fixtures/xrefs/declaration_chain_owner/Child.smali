.class public Lchain/Child;
.super Lchain/Middle;

.method public static own()V
    .registers 0
    return-void
.end method

.method public static call()I
    .registers 1
    invoke-static {}, Lchain/Child;->pick()I
    move-result v0
    return v0
.end method
