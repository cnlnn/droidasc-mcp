.class public Lreview/Revision;
.super Ljava/lang/Object;

.method public static codePresence()V
    .registers 0
    return-void
.end method

.method public static dynamic()V
    .registers 0
    invoke-custom {}, site("go", ()V)@Lfixture/Bootstrap;->link(Ljava/lang/invoke/MethodHandles$Lookup;Ljava/lang/String;Ljava/lang/invoke/MethodType;)Ljava/lang/invoke/CallSite;
    return-void
.end method

.method public static immediate()I
    .registers 1
    const/4 v0, 0x1
    return v0
.end method

.method public static native declaredOnly()V
.end method

.method public static oldOnly()V
    .registers 1
    const-string v0, "a_pad"
    return-void
.end method

.method public static partial()I
    .registers 1
    invoke-custom {}, site("go", ()V)@Lfixture/Bootstrap;->link(Ljava/lang/invoke/MethodHandles$Lookup;Ljava/lang/String;Ljava/lang/invoke/MethodType;)Ljava/lang/invoke/CallSite;
    const/4 v0, 0x1
    return v0
.end method

.method public static polymorphic(Ljava/lang/invoke/MethodHandle;I)I
    .registers 2
    invoke-polymorphic {p0, p1}, Ljava/lang/invoke/MethodHandle;->invoke([Ljava/lang/Object;)Ljava/lang/Object;, (I)I
    move-result p1
    return p1
.end method

.method public static stable()Ljava/lang/String;
    .registers 1
    const-string v0, "z_stable"
    return-object v0
.end method

.method public static string()Ljava/lang/String;
    .registers 1
    const-string v0, "b_old"
    return-object v0
.end method
