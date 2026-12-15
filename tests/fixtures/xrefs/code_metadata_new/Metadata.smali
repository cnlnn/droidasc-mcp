.class public Lreview/Metadata;
.super Ljava/lang/Object;

.method public static changedHandler()V
    .registers 1
    :begin
    const/4 v0, 0x0
    throw v0
    :end
    .catchall {:begin .. :end} :two
    :one
    move-exception v0
    return-void
    :two
    move-exception v0
    return-void
.end method

.method public static changedHandle()V
    .registers 1
    const-method-handle v0, invoke-static@Lfixture/Target;->second()V
    return-void
.end method

.method public static changedSite()V
    .registers 1
    const/4 v0, 0x0
    invoke-custom/range {v0 .. v0}, site("go", (I)V, 0x2)@Lfixture/Bootstrap;->link(Ljava/lang/invoke/MethodHandles$Lookup;Ljava/lang/String;Ljava/lang/invoke/MethodType;I)Ljava/lang/invoke/CallSite;
    return-void
.end method

.method public static changedType()V
    .registers 1
    :begin
    const/4 v0, 0x0
    throw v0
    :end
    .catch Ljava/lang/IllegalStateException; {:begin .. :end} :one
    :one
    move-exception v0
    return-void
.end method

.method public static padPool()V
    .registers 1
    const-class v0, Lfixture/Pad;
    return-void
.end method

.method public static stableCatch()V
    .registers 1
    :begin
    const/4 v0, 0x0
    throw v0
    :end
    .catch Ljava/lang/RuntimeException; {:begin .. :end} :one
    .catchall {:begin .. :end} :fallback
    :one
    move-exception v0
    return-void
    :fallback
    move-exception v0
    return-void
.end method

.method public static stableSite()V
    .registers 0
    invoke-custom {}, stable("keep", ()V, "z_keep")@Lfixture/Bootstrap;->keep(Ljava/lang/invoke/MethodHandles$Lookup;Ljava/lang/String;Ljava/lang/invoke/MethodType;Ljava/lang/String;)Ljava/lang/invoke/CallSite;
    return-void
.end method
