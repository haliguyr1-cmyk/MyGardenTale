CREATE TABLE "comp_weeks" (
	"week" date NOT NULL,
	"rank" integer,
	"guild" text NOT NULL,
	"guild_code" text,
	"level" integer,
	"members" text,
	"points" integer,
	"avg_points" integer,
	CONSTRAINT "comp_weeks_week_guild_pk" PRIMARY KEY("week","guild")
);
--> statement-breakpoint
CREATE TABLE "member_days" (
	"player_id" integer NOT NULL,
	"day" date NOT NULL,
	"construction" integer,
	"comp_quests" integer,
	"comp_points" integer,
	CONSTRAINT "member_days_player_id_day_pk" PRIMARY KEY("player_id","day")
);
--> statement-breakpoint
CREATE TABLE "member_snapshots" (
	"player_id" integer NOT NULL,
	"day" date NOT NULL,
	"contribution" integer,
	"level" integer,
	"role" text,
	CONSTRAINT "member_snapshots_player_id_day_pk" PRIMARY KEY("player_id","day")
);
--> statement-breakpoint
ALTER TABLE "imports" ADD COLUMN "guild" jsonb;--> statement-breakpoint
ALTER TABLE "players" ADD COLUMN "guild_status" text;--> statement-breakpoint
ALTER TABLE "players" ADD COLUMN "role" text;--> statement-breakpoint
ALTER TABLE "players" ADD COLUMN "level" integer;--> statement-breakpoint
ALTER TABLE "players" ADD COLUMN "contribution" integer;--> statement-breakpoint
ALTER TABLE "players" ADD COLUMN "stats_day" date;--> statement-breakpoint
ALTER TABLE "member_days" ADD CONSTRAINT "member_days_player_id_players_id_fk" FOREIGN KEY ("player_id") REFERENCES "public"."players"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "member_snapshots" ADD CONSTRAINT "member_snapshots_player_id_players_id_fk" FOREIGN KEY ("player_id") REFERENCES "public"."players"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
CREATE INDEX "member_days_day_idx" ON "member_days" USING btree ("day");