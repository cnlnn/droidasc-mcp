.class public Ldynamic/Constants;
.super Ljava/lang/Object;

.method public static refs()V
    .locals 2
    const-method-handle v0, invoke-static@Ldynamic/Target;->method()V
    invoke-static {}, Ldynamic/Target;->method()V
    const-method-handle v0, static-get@Ldynamic/Target;->value:I
    sget v0, Ldynamic/Target;->value:I
    const-method-type v0, (II)I
    invoke-polymorphic {v0, v1}, Ljava/lang/invoke/MethodHandle;->invokeExact([Ljava/lang/Object;)Ljava/lang/Object;, (I)I
    invoke-polymorphic/range {v0 .. v1}, Ljava/lang/invoke/MethodHandle;->invokeExact([Ljava/lang/Object;)Ljava/lang/Object;, (I)I
    return-void
.end method
