CREATE TABLE "codes" (
	"id" serial PRIMARY KEY NOT NULL,
	"code" text NOT NULL,
	"kind" text DEFAULT 'gift' NOT NULL,
	"window" text,
	"rewards" text,
	"expires_at" timestamp with time zone,
	"posted_by" text,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "codes_code_unique" UNIQUE("code")
);
--> statement-breakpoint
CREATE TABLE "flower_aliases" (
	"key" text PRIMARY KEY NOT NULL,
	"name" text NOT NULL,
	"flower_id" integer NOT NULL,
	"source" text DEFAULT 'sheet' NOT NULL
);
--> statement-breakpoint
CREATE TABLE "flower_owners" (
	"flower_id" integer NOT NULL,
	"player_id" integer NOT NULL,
	"source" text DEFAULT 'sheet' NOT NULL,
	"added_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "flower_owners_flower_id_player_id_pk" PRIMARY KEY("flower_id","player_id")
);
--> statement-breakpoint
CREATE TABLE "flowers" (
	"id" serial PRIMARY KEY NOT NULL,
	"slug" text NOT NULL,
	"name" text NOT NULL,
	"wiki_title" text,
	"image_url" text,
	"description" text,
	"price" integer,
	"exp" integer,
	"rarity" text,
	"flower_type" text,
	"seasons" text[] DEFAULT '{}'::text[] NOT NULL,
	"light" text,
	"color" text,
	"source" text,
	"vase" text,
	"materials" text,
	"wiki" jsonb,
	"points" integer,
	"trackable" boolean DEFAULT true NOT NULL,
	"wiki_synced_at" timestamp with time zone,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "flowers_slug_unique" UNIQUE("slug"),
	CONSTRAINT "flowers_wiki_title_unique" UNIQUE("wiki_title")
);
--> statement-breakpoint
CREATE TABLE "imports" (
	"id" serial PRIMARY KEY NOT NULL,
	"filename" text NOT NULL,
	"created_by" text,
	"parsed" jsonb NOT NULL,
	"summary" jsonb,
	"status" text DEFAULT 'preview' NOT NULL,
	"mode" text,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
CREATE TABLE "missing_reports" (
	"id" serial PRIMARY KEY NOT NULL,
	"raw_name" text NOT NULL,
	"reported_by" text,
	"reported_by_name" text,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
CREATE TABLE "players" (
	"id" serial PRIMARY KEY NOT NULL,
	"name" text NOT NULL,
	"server" integer NOT NULL,
	"discord_id" text,
	"discord_name" text,
	"avatar_url" text,
	"is_member" boolean DEFAULT false NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "players_discord_id_unique" UNIQUE("discord_id")
);
--> statement-breakpoint
CREATE TABLE "requests" (
	"id" serial PRIMARY KEY NOT NULL,
	"flower_id" integer NOT NULL,
	"requester_discord_id" text,
	"requester_name" text NOT NULL,
	"quantity" integer NOT NULL,
	"delivery" text NOT NULL,
	"note" text,
	"status" text DEFAULT 'open' NOT NULL,
	"filled_by" text,
	"closed_at" timestamp with time zone,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
CREATE TABLE "settings" (
	"key" text PRIMARY KEY NOT NULL,
	"value" jsonb,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
ALTER TABLE "flower_aliases" ADD CONSTRAINT "flower_aliases_flower_id_flowers_id_fk" FOREIGN KEY ("flower_id") REFERENCES "public"."flowers"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "flower_owners" ADD CONSTRAINT "flower_owners_flower_id_flowers_id_fk" FOREIGN KEY ("flower_id") REFERENCES "public"."flowers"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "flower_owners" ADD CONSTRAINT "flower_owners_player_id_players_id_fk" FOREIGN KEY ("player_id") REFERENCES "public"."players"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "requests" ADD CONSTRAINT "requests_flower_id_flowers_id_fk" FOREIGN KEY ("flower_id") REFERENCES "public"."flowers"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
CREATE INDEX "flower_owners_player_idx" ON "flower_owners" USING btree ("player_id");--> statement-breakpoint
CREATE INDEX "flowers_points_idx" ON "flowers" USING btree ("points");--> statement-breakpoint
CREATE UNIQUE INDEX "players_server_name_idx" ON "players" USING btree ("server",lower("name"));--> statement-breakpoint
CREATE INDEX "requests_status_idx" ON "requests" USING btree ("status");