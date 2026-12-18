CREATE TABLE "christmas_trees" (
	"id" serial PRIMARY KEY NOT NULL,
	"year" integer NOT NULL,
	"discord_id" text NOT NULL,
	"name" text NOT NULL,
	"decorators" text[] DEFAULT '{}'::text[] NOT NULL,
	"note" text,
	"image" text,
	"status" text DEFAULT 'pending' NOT NULL,
	"message_id" text,
	"channel_id" text,
	"error" text,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX "christmas_trees_year_member_idx" ON "christmas_trees" USING btree ("year","discord_id");--> statement-breakpoint
CREATE INDEX "christmas_trees_status_idx" ON "christmas_trees" USING btree ("status");