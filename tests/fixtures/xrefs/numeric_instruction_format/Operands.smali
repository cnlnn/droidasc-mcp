.class public Lprobe/Operands;
.super Ljava/lang/Object;

.method public static scalar(I)I
    .registers 3
    const/16 v0, 0x1234
    const/16 v1, -0x1234
    add-int/2addr v0, v1
    if-nez p0, :done
    add-int/lit8 v0, v0, 0x55
    :done
    return v0
.end method

.method public static strings()Ljava/lang/String;
    .registers 2
    const-string v0, "literal[a+b].c"
    const-string/jumbo v1, "\u6587\u672c\ud83e\uddea"
    return-object v0
.end method
