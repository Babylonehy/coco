export type ConflictStrategy = 'merge' | 'overwrite';

export interface KnowledgeImportCounts {
  added: number;
  skipped: number;
}

export interface DataImportSummary {
  settings: {
    applied: string[];
    skipped: string[];
  };
  conversations: {
    added: number;
    merged: number;
    skipped: number;
    overwritten: number;
  };
  memory: {
    user_memory: string;
    evolved_memory: string;
    observations: KnowledgeImportCounts;
    propositions: KnowledgeImportCounts;
    proposition_updates: KnowledgeImportCounts;
  };
  session_records?: {
    sessions: number;
    observations: KnowledgeImportCounts;
    feedback: KnowledgeImportCounts;
    tutor_calls: KnowledgeImportCounts;
    decisions: KnowledgeImportCounts;
    episodes: KnowledgeImportCounts;
    progress_judgments: KnowledgeImportCounts;
    activity_history: KnowledgeImportCounts;
  };
  personalization?: {
    signals: KnowledgeImportCounts;
    revised_labels: KnowledgeImportCounts;
    retrospective_trace: KnowledgeImportCounts;
    checkpoints_applied: number;
    memory_drafts_applied: number;
    runs_applied: number;
    custom_prompts_applied: number;
    extra_files_applied: number;
  };
  sensing?: {
    exclusions_applied: boolean;
    actions_databases: number;
    actions_observations: KnowledgeImportCounts;
  };
  screen_history?: {
    metadata_files_applied: number;
    frames: KnowledgeImportCounts;
    seen: KnowledgeImportCounts;
    handled: KnowledgeImportCounts;
  };
  runtime_data?: {
    token_usage_requests: KnowledgeImportCounts;
    workspace_permissions_applied: number;
    command_approvals_applied: number;
    additional_files_applied: number;
  };
}

export interface DataImportResult {
  valid: boolean;
  dry_run: boolean;
  schema_version: number;
  format?: string;
  exported_at?: string | null;
  conflict_strategy: ConflictStrategy;
  summary: DataImportSummary;
  warnings: string[];
}

export interface DataExportSummary {
  schema_version: number;
  format?: string;
  exported_at: string;
  redacted_secrets: boolean;
  redacted_secrets_count: number;
  settings_sections: string[];
  conversation_count: number;
  observation_count: number;
  proposition_count: number;
  proposition_update_count: number;
  has_user_memory: boolean;
  has_evolved_memory: boolean;
  sections?: string[];
  session_count?: number;
  feedback_count?: number;
  personalization_signals_count?: number;
  screen_history_frames_count?: number;
  checksum?: string;
}

export interface ExportUserDataResponse {
  canceled?: boolean;
  success?: boolean;
  filePath?: string;
  summary?: DataExportSummary;
  error?: string;
}

export interface SelectImportFileResponse {
  canceled?: boolean;
  valid?: boolean;
  filePath?: string;
  preview?: DataImportResult;
  error?: string;
  errors?: string[];
}

export interface ImportUserDataResponse {
  success?: boolean;
  result?: DataImportResult;
  error?: string;
  errors?: string[];
}
