export type Role = 'admin' | 'analyst' | 'viewer'
export interface User {
  id: number
  email: string
  full_name: string
  role: Role
  is_active: boolean
  viewer_of_id: number | null
  created_at: string
}
export interface TokenOut {
  access_token: string
  expires_in: number
  user: User
}
export interface Dataset {
  id: number
  name: string
  original_filename: string
  file_type: string
  size_bytes: number
  content_sha256: string
  row_count: number
  column_count: number
  version: number
  root_id: number | null
  parent_dataset_id: number | null
  created_at: string
}
export interface DocumentRow {
  id: number
  filename: string
  file_type: string
  mime_type: string
  size_bytes: number
  page_count: number | null
  status: string
  index_version: number
  embedding_model: string | null
  chunk_size: number | null
  chunk_overlap: number | null
  chunk_count: number
  error: string | null
  created_at: string
  updated_at: string
}
export interface Model {
  id: number
  name: string
  version: number
  task_type: 'classification' | 'regression' | 'clustering'
  algorithm: string
  framework: string
  status: string
  dataset_id: number | null
  dataset_version: number
  dataset_sha256: string
  target_column: string | null
  random_seed: number
  hyperparameters: Record<string, unknown>
  dependency_versions: Record<string, string>
  code_version: string | null
  artifact_sha256: string | null
  artifact_size: number | null
  metrics_summary: Record<string, number | null>
  training_group: string | null
  split_config: Record<string, unknown>
  error: string | null
  created_at: string
}
export interface ModelDetail extends Model {
  feature_schema: { features?: { name: string; kind: string; [k: string]: unknown }[]; [k: string]: unknown }
  preprocessing: Record<string, unknown>
}
export interface ApiKey {
  id: number
  name: string
  key_prefix: string
  scopes: string[]
  rate_limit_per_minute: number
  expires_at: string
  revoked_at: string | null
  revoke_reason: string | null
  rotated_from_id: number | null
  last_used_at: string | null
  created_at: string
  owner_id: number
}
export interface ReportRow {
  id: number
  kind: string
  title: string
  summary: string
  sources: Record<string, unknown>[]
  run_id: number | null
  created_at: string
}
