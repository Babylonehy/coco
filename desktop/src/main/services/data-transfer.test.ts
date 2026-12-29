import fs from 'fs';
import os from 'os';
import path from 'path';
import {
  defaultBackupFilename,
  extractBackendError,
  fetchExportBundle,
  readAndParseBundleFile,
  requestImportBundle,
  summarizeExportBundle,
  syncImportedTimingIntervals,
  writeBundleAtomically,
} from './data-transfer';
import { DEFAULT_TIMING_INTERVALS } from '../../shared/timing-intervals';

describe('main/services/data-transfer', () => {
  let tmpDir: string;

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'coco-data-transfer-'));
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  test('defaultBackupFilename formats YYYY-MM-DD', () => {
    const date = new Date(2026, 11, 28); // Dec 28, 2026
    expect(defaultBackupFilename(date)).toBe('coco-backup-2026-12-28.json');
  });

  test('writeBundleAtomically and readAndParseBundleFile round-trip cleanly', () => {
    const target = path.join(tmpDir, 'nested', 'backup.json');
    const payload = {
      schema_version: 1,
      app: 'coco',
      conversations: [{ sessionId: 's1', messages: [] }],
    };
    writeBundleAtomically(target, payload);
    expect(readAndParseBundleFile(target)).toEqual(payload);
  });

  test('readAndParseBundleFile rejects corrupt JSON with a clear error', () => {
    const target = path.join(tmpDir, 'corrupt.json');
    fs.writeFileSync(target, '{ not valid json', 'utf-8');
    expect(() => readAndParseBundleFile(target)).toThrow(/not valid JSON/i);
  });

  test('fetchExportBundle summarizes backend export payload', async () => {
    const mockHttp = {
      get: jest.fn(async () => ({
        data: {
          schema_version: 1,
          app: 'coco',
          exported_at: '2026-12-28T10:00:00Z',
          redacted_secrets: true,
          redacted_secrets_count: 3,
          settings: { profile: {}, intervals: {} },
          conversations: [{ sessionId: 's1', messages: [] }],
          memory: {
            user_memory: 'Remember this',
            evolved_memory: '',
            knowledge: {
              observations: [{ id: 'o1' }],
              propositions: [{ id: 1 }, { id: 2 }],
              proposition_updates: [],
            },
          },
        },
      })),
      post: jest.fn(),
    };

    const { summary } = await fetchExportBundle(
      'http://127.0.0.1:8081',
      mockHttp as any,
    );
    expect(mockHttp.get).toHaveBeenCalledWith(
      'http://127.0.0.1:8081/data/export',
      expect.objectContaining({ timeout: 30000 }),
    );
    expect(summary).toEqual({
      schema_version: 1,
      exported_at: '2026-12-28T10:00:00Z',
      redacted_secrets: true,
      redacted_secrets_count: 3,
      settings_sections: ['profile', 'intervals'],
      conversation_count: 1,
      observation_count: 1,
      proposition_count: 2,
      proposition_update_count: 0,
      has_user_memory: true,
      has_evolved_memory: false,
    });
  });

  test('requestImportBundle forwards conflict_strategy and dry_run to backend', async () => {
    const response = {
      valid: true,
      dry_run: true,
      schema_version: 1,
      conflict_strategy: 'merge' as const,
      summary: {
        settings: { applied: ['profile'], skipped: [] },
        conversations: { added: 1, merged: 0, skipped: 0, overwritten: 0 },
        memory: {
          user_memory: 'added',
          evolved_memory: 'skipped',
          observations: { added: 1, skipped: 0 },
          propositions: { added: 0, skipped: 0 },
          proposition_updates: { added: 0, skipped: 0 },
        },
      },
      warnings: [],
    };
    const mockHttp = {
      get: jest.fn(),
      post: jest.fn(async () => ({ data: response })),
    };

    const bundle = { app: 'coco', schema_version: 1 };
    const result = await requestImportBundle(
      'http://127.0.0.1:8081',
      bundle,
      { conflictStrategy: 'merge', dryRun: true },
      mockHttp as any,
    );

    expect(mockHttp.post).toHaveBeenCalledWith(
      'http://127.0.0.1:8081/data/import',
      { bundle, conflict_strategy: 'merge', dry_run: true },
      expect.objectContaining({ timeout: 60000 }),
    );
    expect(result).toEqual(response);
  });

  test('extractBackendError unwraps structured validation errors and connection failures', () => {
    expect(
      extractBackendError({
        response: {
          data: {
            detail: {
              message: 'Unsupported schema_version 99.',
              errors: ['Unsupported schema_version 99.'],
            },
          },
        },
      }),
    ).toEqual({
      message: 'Unsupported schema_version 99.',
      errors: ['Unsupported schema_version 99.'],
    });

    expect(
      extractBackendError(new Error('connect ECONNREFUSED 127.0.0.1:8081'))
        .message,
    ).toMatch(/Could not reach the local Coco backend/i);
  });

  test('summarizeExportBundle handles missing optional fields safely', () => {
    expect(summarizeExportBundle({})).toMatchObject({
      schema_version: 1,
      conversation_count: 0,
      observation_count: 0,
      proposition_count: 0,
      has_user_memory: false,
    });
  });

  test('summarizeExportBundle extracts v2 format, manifest counts, sections, and checksum', () => {
    const v2Bundle = {
      schema_version: 2,
      format: 'coco.backend-export.v2',
      app: 'coco',
      exported_at: '2026-12-28T12:00:00Z',
      redacted_secrets: true,
      redacted_secrets_count: 4,
      manifest: {
        schema_version: 2,
        format: 'coco.backend-export.v2',
        exported_at: '2026-12-28T12:00:00Z',
        sections: [
          'conversations',
          'memory',
          'personalization',
          'runtime_data',
          'screen_history',
          'sensing',
          'session_records',
          'settings',
        ],
        counts: {
          session_records: { sessions: 2, feedback: 5 },
          personalization: { signals: 7 },
          screen_history: { frames: 12 },
        },
        checksums: {
          algorithm: 'sha256',
          sections: {},
          bundle: 'a'.repeat(64),
        },
      },
      settings: { profile: {}, timing_intervals: {} },
      conversations: [{ sessionId: 's1', messages: [] }],
      memory: {
        user_memory: 'Notes',
        evolved_memory: 'Evolved',
        knowledge: {
          observations: [{ id: 'o1' }],
          propositions: [],
          proposition_updates: [],
        },
      },
    };

    const summary = summarizeExportBundle(v2Bundle);
    expect(summary).toEqual({
      schema_version: 2,
      format: 'coco.backend-export.v2',
      exported_at: '2026-12-28T12:00:00Z',
      redacted_secrets: true,
      redacted_secrets_count: 4,
      settings_sections: ['profile', 'timing_intervals'],
      conversation_count: 1,
      observation_count: 1,
      proposition_count: 0,
      proposition_update_count: 0,
      has_user_memory: true,
      has_evolved_memory: true,
      sections: v2Bundle.manifest.sections,
      session_count: 2,
      feedback_count: 5,
      personalization_signals_count: 7,
      screen_history_frames_count: 12,
      checksum: 'a'.repeat(64),
    });
  });

  test('syncImportedTimingIntervals skips when timing_intervals was not applied', async () => {
    const readIntervals = jest.fn(() => DEFAULT_TIMING_INTERVALS);
    const applyToSensing = jest.fn();
    const broadcast = jest.fn();

    const result = await syncImportedTimingIntervals({
      appliedSettings: ['profile', 'intervals'],
      readIntervals,
      applyToSensing,
      broadcast,
    });

    expect(result).toBeNull();
    expect(readIntervals).not.toHaveBeenCalled();
    expect(applyToSensing).not.toHaveBeenCalled();
    expect(broadcast).not.toHaveBeenCalled();
  });

  test('syncImportedTimingIntervals reloads, applies live, and broadcasts when applied', async () => {
    const imported = {
      ...DEFAULT_TIMING_INTERVALS,
      capture_frame_interval_ms: 400,
      observer_interval_seconds: 90,
    };
    const readIntervals = jest.fn(() => imported);
    const applyToSensing = jest.fn(async (next) => next);
    const broadcast = jest.fn();

    const result = await syncImportedTimingIntervals({
      appliedSettings: ['profile', 'timing_intervals'],
      readIntervals,
      applyToSensing,
      broadcast,
    });

    expect(readIntervals).toHaveBeenCalledTimes(1);
    expect(applyToSensing).toHaveBeenCalledWith(imported);
    expect(broadcast).toHaveBeenCalledWith({
      success: true,
      intervals: imported,
    });
    expect(result).toEqual(imported);
  });

  test('syncImportedTimingIntervals still broadcasts disk values when sensing is offline', async () => {
    const imported = {
      ...DEFAULT_TIMING_INTERVALS,
      event_debounce_ms: 1500,
    };
    const onError = jest.fn();
    const broadcast = jest.fn();

    const result = await syncImportedTimingIntervals({
      appliedSettings: ['timing_intervals'],
      readIntervals: () => imported,
      applyToSensing: async () => {
        throw new Error('ECONNREFUSED');
      },
      broadcast,
      onError,
    });

    expect(onError).toHaveBeenCalledTimes(1);
    expect(broadcast).toHaveBeenCalledWith({
      success: true,
      intervals: imported,
    });
    expect(result).toEqual(imported);
  });
});
