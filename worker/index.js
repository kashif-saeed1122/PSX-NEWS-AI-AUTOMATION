// Cloudflare Worker that fronts the FastAPI backend container.
//
// All HTTP traffic is forwarded to ONE shared container instance ("singleton").
// Pinning to a single instance is deliberate: backend/main.py keeps the pipeline
// lock (_pipeline_lock) and SSE state in process memory, so two instances would
// let the pipeline run twice. If you later move that state to the DB/Redis, you
// can route by name and raise max_instances in wrangler.jsonc.
import { Container } from "@cloudflare/containers";
import { env } from "cloudflare:workers";

export class Backend extends Container {
  // Must match the port uvicorn listens on (see Dockerfile CMD).
  defaultPort = 8000;

  // Keep the container warm for 20 min after the last request, then sleep
  // (you stop paying while it's asleep). First request after sleep cold-starts.
  sleepAfter = "20m";

  // Worker secrets (set via `wrangler secret put NAME`) are forwarded into the
  // container's process environment, where python-dotenv / os.getenv pick them up.
  envVars = {
    DATABASE_URL:          env.DATABASE_URL,
    OPENAI_API_KEY:        env.OPENAI_API_KEY,
    CORS_ORIGINS:          env.CORS_ORIGINS,
    ADMIN_USERNAME:        env.ADMIN_USERNAME,
    ADMIN_PASSWORD:        env.ADMIN_PASSWORD,
    JWT_SECRET:            env.JWT_SECRET,
    // Optional integrations — leave the secret unset if you don't use them.
    AUTO_POST:             env.AUTO_POST,
    FACEBOOK_PAGE_ID:      env.FACEBOOK_PAGE_ID,
    FACEBOOK_ACCESS_TOKEN: env.FACEBOOK_ACCESS_TOKEN,
    FREE_WA_GROUP_LINK:    env.FREE_WA_GROUP_LINK,
    PAID_CHANNEL_LINK:     env.PAID_CHANNEL_LINK,
    TWILIO_ACCOUNT_SID:    env.TWILIO_ACCOUNT_SID,
    TWILIO_AUTH_TOKEN:     env.TWILIO_AUTH_TOKEN,
    TWILIO_WHATSAPP_FROM:  env.TWILIO_WHATSAPP_FROM,
  };
}

export default {
  async fetch(request) {
    return env.BACKEND.getByName("singleton").fetch(request);
  },
};
