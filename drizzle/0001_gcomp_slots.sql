CREATE TABLE "gcomp_slots" (
	"slot" integer PRIMARY KEY NOT NULL,
	"label" text,
	"flower_id" integer,
	"state" text DEFAULT 'available' NOT NULL,
	"points" integer,
	"gold" boolean DEFAULT false NOT NULL,
	"image" text,
	"ready_at" timestamp with time zone,
	"updated_by" text,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
ALTER TABLE "gcomp_slots" ADD CONSTRAINT "gcomp_slots_flower_id_flowers_id_fk" FOREIGN KEY ("flower_id") REFERENCES "public"."flowers"("id") ON DELETE set null ON UPDATE no action;