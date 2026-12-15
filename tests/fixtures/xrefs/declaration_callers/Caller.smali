.class public Lcalls/Caller;
.super Ljava/lang/Object;

.method public static run(Lcalls/Anchor;Lcalls/Leaf;Lcalls/ChildIface;Lcalls/Shadow;)V
    .registers 5
    invoke-interface {p0}, Lcalls/Anchor;->ping()I
    invoke-virtual {p1}, Lcalls/Leaf;->ping()I
    invoke-interface {p2}, Lcalls/ChildIface;->ping()I
    invoke-virtual {p3}, Lcalls/Shadow;->ping()I
    const/4 v0, 0x0
    invoke-virtual {p1, v0}, Lcalls/Leaf;->ping(I)I
    invoke-virtual {p1}, Lcalls/Leaf;->pong()V
    invoke-static {}, Lcalls/Leaf;->utility()V
    return-void
.end method

.method public static unknown(Lcalls/Partial;)V
    .registers 1
    invoke-virtual {p0}, Lcalls/Partial;->ping()I
    return-void
.end method

.method public static overrides(Lcalls/Override;Lcalls/BelowOverride;)V
    .registers 2
    invoke-virtual {p0}, Lcalls/Override;->ping()I
    invoke-virtual {p1}, Lcalls/BelowOverride;->ping()I
    return-void
.end method
