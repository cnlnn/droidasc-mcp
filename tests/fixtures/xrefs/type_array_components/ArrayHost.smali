.class public Larrays/ArrayHost;
.super Ljava/lang/Object;

.annotation runtime Larrays/Marker;
    value = [Larrays/Element;
.end annotation

.field public third:[[[Larrays/Element;
.field public other:[Larrays/ElementSuffix;
.field public primitive:[I

.method public static allocate(I)[[Larrays/Element;
    .registers 2
    new-array v0, p0, [[Larrays/Element;
    return-object v0
.end method

.method public static pass(Larrays/Element;[Larrays/Element;[[Larrays/Element;)[[Larrays/Element;
    .registers 3
    return-object p2
.end method
