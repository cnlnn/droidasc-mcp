.class public Lprobe/Calls;
.super Ljava/lang/Object;

.method public static caller()V
    .registers 5
    const/4 v0, 0x1
    move v1, v0
    move v2, v0
    move v3, v0
    move v4, v0
    invoke-static {}, Lprobe/Calls;->target()V
    invoke-static {v0}, Lprobe/Calls;->target(I)V
    invoke-static {v4, v3, v2, v1, v0}, Lprobe/Calls;->target(IIIII)V
    invoke-static/range {v0 .. v0}, Lprobe/Calls;->target(I)V
    invoke-static/range {v0 .. v4}, Lprobe/Calls;->target(IIIII)V
    filled-new-array {v2, v0}, [I
    move-result-object v0
    const/4 v0, 0x5
    const-string v1, "{v0 .. v4}"
    filled-new-array/range {v2 .. v4}, [I
    move-result-object v0
    return-void
.end method

.method public static target()V
    .registers 0
    return-void
.end method

.method public static target(I)V
    .registers 1
    return-void
.end method

.method public static target(IIIII)V
    .registers 5
    return-void
.end method
