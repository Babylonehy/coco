import fs from 'fs';
import path from 'path';
import axios from 'axios';
import type {
  ConflictStrategy,
  DataExportSummary,
  DataImportResult,
} from '../../shared/data-transfer';
import type { TimingIntervals } from '../../shared/timing-intervals';

export interface HttpClient {
  get: <T = unknown>(
    url: string,
    config?: { timeout?: number },
  ) => Promise<{ data: T }>;
  post: <T = unknown>(
    url: string,
    data?: unknown,
    config?: { timeout?: number },
  ) => Promise<{ data: T }>;
}

export function defaultBackupFilename(now = new Date()): string {
  const yyyy = now.getFullYear();
  const mm = String(now.getMonth() + 1).padStart(2, '0');
  const dd = String(now.getDate()).padStart(2, '0');
  return `coco-backup-${yyyy}-${mm}-${dd}.json`;
}

export function summarizeExportBundle(
  bundle: Record<string, any>,
): DataExportSummary {
  const settings =
    bundle.settings && typeof bundle.settings === 'object'
      ? bundle.settings
      : {};
  const conversations = Array.isArray(bundle.conversations)
    ? bundle.conversations
    : [];
  const memory =
    bundle.memory && typeof bundle.memory === 'object' ? bundle.memory : {};
  const knowledge =
    memory.knowledge && typeof memory.knowledge === 'object'
      ? memory.knowledge
      : {};
  const schemaVersion = Number(bundle.schema_version ?? 1);
  const summary: DataExportSummary = {
    schema_version: schemaVersion,
    exported_at: String(bundle.exported_at ?? ''),
    redacted_secrets: bundle.redacted_secrets !== false,
    redacted_secrets_count: Number(bundle.redacted_secrets_count ?? 0),
    settings_sections: Object.keys(settings),
    conversation_count: conversations.length,
    observation_count: Array.isArray(knowledge.observations)
      ? knowledge.observations.length
      : 0,
    proposition_count: Array.isArray(knowledge.propositions)
      ? knowledge.propositions.length
      : 0,
    proposition_update_count: Array.isArray(knowledge.proposition_updates)
      ? knowledge.proposition_updates.length
      : 0,
    has_user_memory:
      typeof memory.user_memory === 'string' &&
      memory.user_memory.trim().length > 0,
    has_evolved_memory:
      typeof memory.evolved_memory === 'string' &&
      memory.evolved_memory.trim().length > 0,
  };

  if (schemaVersion >= 2 || bundle.manifest || bundle.format) {
    const manifest =
      bundle.manifest && typeof bundle.manifest === 'object'
        ? bundle.manifest
        : {};
    const counts =
      manifest.counts && typeof manifest.counts === 'object'
        ? manifest.counts
        : {};
    const sessionRecords =
      bundle.session_records && typeof bundle.session_records === 'object'
        ? bundle.session_records
        : {};
    const personalization =
      bundle.personalization && typeof bundle.personalization === 'object'
        ? bundle.personalization
        : {};
    const screenHistory =
      bundle.screen_history && typeof bundle.screen_history === 'object'
        ? bundle.screen_history
        : {};

    if (typeof bundle.format === 'string' && bundle.format) {
      summary.format = bundle.format;
    }
    if (Array.isArray(manifest.sections)) {
      summary.sections = manifest.sections.map(String);
    }
    summary.session_count = Number(
      counts.session_records?.sessions ??
        (Array.isArray(sessionRecords.sessions)
          ? sessionRecords.sessions.length
          : 0),
    );
    summary.feedback_count = Number(counts.session_records?.feedback ?? 0);
    summary.personalization_signals_count = Number(
      counts.personalization?.signals ??
        (Array.isArray(personalization.signals)
          ? personalization.signals.length
          : 0),
    );
    summary.screen_history_frames_count = Number(
      counts.screen_history?.frames ??
        (Array.isArray(screenHistory.frames) ? screenHistory.frames.length : 0),
    );
    if (typeof manifest.checksums?.bundle === 'string') {
      summary.checksum = manifest.checksums.bundle;
    }
  }

  return summary;
}

export function writeBundleAtomically(filePath: string, bundle: unknown): void {
  const dir = path.dirname(filePath);
  fs.mkdirSync(dir, { recursive: true });
  const tempPath = `${filePath}.${process.pid}.${Date.now()}.tmp`;
  try {
    fs.writeFileSync(tempPath, `${JSON.stringify(bundle, null, 2)}\n`, {
      encoding: 'utf-8',
      mode: 0o600,
    });
    fs.renameSync(tempPath, filePath);
  } catch (err) {
    try {
      fs.unlinkSync(tempPath);
    } catch {
      /* ignore cleanup error */
    }
    throw err;
  }
}

export function readAndParseBundleFile(filePath: string): unknown {
  let raw: string;
  try {
    raw = fs.readFileSync(filePath, 'utf-8');
  } catch (err) {
    throw new Error(`Could not read backup file: ${(err as Error).message}`);
  }
  try {
    return JSON.parse(raw);
  } catch {
    throw new Error(
      'Selected file is not valid JSON. Choose a valid Coco backup file.',
    );
  }
}

export function extractBackendError(err: unknown): {
  message: string;
  errors?: string[];
} {
  const responseData = (err as { response?: { data?: { detail?: unknown } } })
    ?.response?.data;
  const detail = responseData?.detail;
  if (detail && typeof detail === 'object') {
    const obj = detail as { message?: unknown; errors?: unknown };
    const errors = Array.isArray(obj.errors)
      ? obj.errors.map(String)
      : undefined;
    const message =
      typeof obj.message === 'string' && obj.message.trim()
        ? obj.message
        : errors?.[0] || 'Backup validation failed.';
    return { message, errors };
  }
  if (typeof detail === 'string' && detail.trim()) {
    return { message: detail };
  }
  const errMsg = (err as Error)?.message || String(err);
  if (/ECONNREFUSED|ENOTFOUND|timeout/i.test(errMsg)) {
    return {
      message:
        'Could not reach the local Coco backend service. Make sure Coco services are running and try again.',
    };
  }
  return { message: errMsg };
}

export async function fetchExportBundle(
  tutorBaseUrl: string,
  http: HttpClient = axios,
): Promise<{ bundle: Record<string, unknown>; summary: DataExportSummary }> {
  const resp = await http.get<Record<string, unknown>>(
    `${tutorBaseUrl}/data/export`,
    { timeout: 30_000 },
  );
  const bundle = resp.data;
  if (!bundle || typeof bundle !== 'object') {
    throw new Error('Backend returned an invalid export bundle.');
  }
  return {
    bundle,
    summary: summarizeExportBundle(bundle),
  };
}

export async function requestImportBundle(
  tutorBaseUrl: string,
  bundle: unknown,
  options: { conflictStrategy: ConflictStrategy; dryRun: boolean },
  http: HttpClient = axios,
): Promise<DataImportResult> {
  const resp = await http.post<DataImportResult>(
    `${tutorBaseUrl}/data/import`,
    {
      bundle,
      conflict_strategy: options.conflictStrategy,
      dry_run: options.dryRun,
    },
    { timeout: 60_000 },
  );
  return resp.data;
}

export async function syncImportedTimingIntervals(options: {
  appliedSettings: string[];
  readIntervals: () => TimingIntervals;
  applyToSensing?: (
    intervals: TimingIntervals,
  ) => Promise<TimingIntervals | void>;
  broadcast: (payload: { success: true; intervals: TimingIntervals }) => void;
  onError?: (err: unknown) => void;
}): Promise<TimingIntervals | null> {
  if (!options.appliedSettings.includes('timing_intervals')) {
    return null;
  }
  const diskIntervals = options.readIntervals();
  let finalIntervals = diskIntervals;
  if (options.applyToSensing) {
    try {
      const applied = await options.applyToSensing(diskIntervals);
      if (applied) {
        finalIntervals = applied;
      }
    } catch (err) {
      options.onError?.(err);
    }
  }
  options.broadcast({ success: true, intervals: finalIntervals });
  return finalIntervals;
}
