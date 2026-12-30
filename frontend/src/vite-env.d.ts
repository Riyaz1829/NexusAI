/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Origin of the NexusAI API when it is not served from the same origin (e.g. Vercel + Render). */
  readonly VITE_API_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
