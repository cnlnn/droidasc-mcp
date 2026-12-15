.class public Lfixture/Outer;
.super Lfixture/Parent;
.implements Lfixture/Mid;

.annotation system Ldalvik/annotation/MemberClasses;
    value = { Lfixture/ObfuscatedMember;, Lfixture/OutsideMember; }
.end annotation

.method public static choose()V
    .registers 0
    return-void
.end method

.method public static choose(I)V
    .registers 1
    return-void
.end method
