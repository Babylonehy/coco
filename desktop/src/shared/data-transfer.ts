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
}

export interface DataImportResult {
  valid: boolean;
  dry_run: boolean;
  schema_version: number;
  exported_at?: string | null;
  conflict_strategy: ConflictStrategy;
  summary: DataImportSummary;
  warnings: string[];
}

export interface DataExportSummary {
  schema_version: number;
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
