import { defineCollection } from "astro:content";
import { z } from "astro/zod";
import { docsLoader } from "@astrojs/starlight/loaders";
import { docsSchema } from "@astrojs/starlight/schema";

export const collections = {
  docs: defineCollection({
    loader: docsLoader(),
    // Every page needs a description (search results and link previews use it).
    schema: docsSchema({ extend: z.object({ description: z.string().min(1) }) }),
  }),
};
