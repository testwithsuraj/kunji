// kunji documentation — https://kunji.iamsuraj.me/docs/
// Build: python scripts/gen_docs.py && npm run build   (see docs-site/README.md)
import { defineConfig } from "astro/config";
import starlight from "@astrojs/starlight";
import starlightLinksValidator from "starlight-links-validator";

const SITE = "https://kunji.iamsuraj.me";
const BASE = "/docs";
const OG_IMAGE = `${SITE}/og.png`;

export default defineConfig({
  site: SITE,
  base: BASE,
  trailingSlash: "always",
  telemetry: false,
  integrations: [
    starlight({
      title: "kunji docs",
      description:
        "Documentation for kunji, the free open-source terminal app for chatting with any AI model using your own API keys.",
      logo: { src: "./src/assets/logo.svg", alt: "kunji" },
      favicon: "/favicon.svg",
      social: [
        { icon: "github", label: "GitHub", href: "https://github.com/testwithsuraj/kunji" },
      ],
      editLink: { baseUrl: "https://github.com/testwithsuraj/kunji/edit/main/docs-site/" },
      lastUpdated: true,
      credits: false,
      customCss: [
        "@fontsource/martian-mono/500.css",
        "@fontsource/martian-mono/700.css",
        "./src/styles/kunji.css",
      ],
      head: [
        { tag: "meta", attrs: { property: "og:image", content: OG_IMAGE } },
        { tag: "meta", attrs: { property: "og:image:width", content: "1200" } },
        { tag: "meta", attrs: { property: "og:image:height", content: "630" } },
        { tag: "meta", attrs: { name: "twitter:image", content: OG_IMAGE } },
        { tag: "meta", attrs: { name: "theme-color", content: "#14201A" } },
      ],
      plugins: [starlightLinksValidator({ errorOnLocalLinks: false })],
      sidebar: [
        {
          label: "Start",
          items: [
            { label: "Introduction", slug: "introduction" },
            { label: "Installation", slug: "getting-started/installation" },
            { label: "Quickstart", slug: "getting-started/quickstart" },
            { label: "The menu", slug: "getting-started/menu" },
          ],
        },
        {
          label: "Use kunji",
          items: [
            { label: "Chatting", slug: "guides/chatting" },
            { label: "Models & aliases", slug: "guides/models" },
            { label: "Compare", slug: "guides/compare-models" },
            { label: "Files & images", slug: "guides/attach-files" },
            { label: "History", slug: "guides/chat-history" },
            { label: "Saved prompts", slug: "guides/saved-prompts" },
            { label: "Pipes & scripts", slug: "guides/pipes-and-scripts" },
            { label: "Project instructions", slug: "guides/project-instructions" },
          ],
        },
        {
          label: "Providers",
          collapsed: true,
          items: [
            { autogenerate: { directory: "providers" } },
            { label: "Local models (Ollama)", slug: "guides/local-models-ollama" },
            { label: "Custom servers", slug: "guides/custom-servers" },
          ],
        },
        {
          label: "Costs & safety",
          items: [
            { label: "Costs and budgets", slug: "guides/costs-and-budgets" },
            { label: "How costs are calculated", slug: "concepts/costs" },
            { label: "Privacy and security", slug: "concepts/privacy-and-security" },
            { label: "Keys", slug: "guides/keys" },
          ],
        },
        {
          label: "Reference",
          items: [
            {
              label: "CLI",
              collapsed: true,
              items: [{ autogenerate: { directory: "reference/cli" } }],
            },
            { label: "Chat commands", slug: "reference/chat-commands" },
            { label: "Configuration", slug: "reference/configuration" },
            { label: "Environment variables", slug: "reference/environment-variables" },
            { label: "Files", slug: "reference/files" },
          ],
        },
        {
          label: "Help",
          items: [
            { label: "Troubleshooting", slug: "help/troubleshooting" },
            { label: "FAQ", slug: "help/faq" },
            { label: "Contributing", slug: "help/contributing" },
            { label: "Changelog", slug: "releases/changelog" },
            { label: "kunji website", link: "/" },
          ],
        },
        {
          label: "Guides & articles",
          collapsed: true,
          items: [
            { label: "Fallback models", slug: "guides/fallback" },
            { label: "Example config files", slug: "guides/example-configs" },
            { label: "Upgrade kunji", slug: "guides/upgrading" },
            { label: "Shell completion", slug: "guides/shell-completion" },
            { label: "Use Claude in the terminal", slug: "how-to/claude-in-the-terminal" },
            { label: "Free AI CLI for Windows", slug: "how-to/free-ai-cli-windows" },
            { label: "Groq API from the command line", slug: "how-to/groq-api-command-line" },
            { label: "ChatGPT API vs Plus cost", slug: "how-to/chatgpt-api-vs-plus-cost" },
            { label: "AI git commit messages", slug: "how-to/ai-git-commit-messages" },
          ],
        },
      ],
    }),
  ],
});
