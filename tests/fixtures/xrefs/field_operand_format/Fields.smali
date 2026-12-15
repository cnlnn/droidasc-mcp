.class public Lprobe/Fields;
.super Ljava/lang/Object;

.field public static local:I
.field public wide:J

.method public static access(Lprobe/Fields;Loutside/Owner;)V
    .registers 4
    sget v0, Lprobe/Fields;->local:I
    sput v0, Lprobe/Fields;->local:I
    iget-wide v0, p0, Lprobe/Fields;->wide:J
    iput-wide v0, p0, Lprobe/Fields;->wide:J
    sget-object v0, Loutside/Owner;->global:[Ljava/lang/String;
    sput-object v0, Loutside/Owner;->global:[Ljava/lang/String;
    iget-boolean v0, p1, Loutside/Owner;->flag:Z
    iput-boolean v0, p1, Loutside/Owner;->flag:Z
    const-string v1, "probe->literal:I"
    return-void
.end method
