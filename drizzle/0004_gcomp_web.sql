CREATE TABLE "gcomp_batches" (
	"id" serial PRIMARY KEY NOT NULL,
	"by" text,
	"status" text DEFAULT 'open' NOT NULL,
	"result" jsonb,
	"error" text,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
CREATE TABLE "gcomp_labels" (
	"id" serial PRIMARY KEY NOT NULL,
	"slot" integer NOT NULL,
	"name" text NOT NULL,
	"flower_id" integer,
	"image" text,
	"by" text,
	"learned" boolean DEFAULT false NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
CREATE TABLE "gcomp_shots" (
	"id" serial PRIMARY KEY NOT NULL,
	"batch_id" integer NOT NULL,
	"image" text NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
ALTER TABLE "gcomp_labels" ADD CONSTRAINT "gcomp_labels_flower_id_flowers_id_fk" FOREIGN KEY ("flower_id") REFERENCES "public"."flowers"("id") ON DELETE set null ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "gcomp_shots" ADD CONSTRAINT "gcomp_shots_batch_id_gcomp_batches_id_fk" FOREIGN KEY ("batch_id") REFERENCES "public"."gcomp_batches"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
CREATE INDEX "gcomp_batches_status_idx" ON "gcomp_batches" USING btree ("status");--> statement-breakpoint
CREATE INDEX "gcomp_shots_batch_idx" ON "gcomp_shots" USING btree ("batch_id");