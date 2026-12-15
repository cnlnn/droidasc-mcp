.class public Lfixture/Selector;
.super Ljava/lang/Object;

.field public static `last result`:Lfixture/`Payload Type`;

.method public static `status check`()I
    .registers 1
    const/4 v0, 0x3
    return v0
.end method

.method public static `status check`(Lfixture/`Payload Type`;)Lfixture/`Payload Type`;
    .registers 1
    .line 40
    check-cast p0, Lfixture/`Payload Type`;
    sput-object p0, Lfixture/Selector;->`last result`:Lfixture/`Payload Type`;
    return-object p0
.end method

.method public static `status check`(Lfixture/PayloadType;)Lfixture/PayloadType;
    .registers 1
    return-object p0
.end method

.method public static read()Lfixture/`Payload Type`;
    .registers 1
    sget-object v0, Lfixture/Selector;->`last result`:Lfixture/`Payload Type`;
    return-object v0
.end method

.method public static narrow(Lfixture/`Payload Type`;)V
    .registers 1
    check-cast p0, Lfixture/`Payload Type`;
    return-void
.end method

.method public static narrow(Lfixture/PayloadType;)V
    .registers 1
    return-void
.end method
