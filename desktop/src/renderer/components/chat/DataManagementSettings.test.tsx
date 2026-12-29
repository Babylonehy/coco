import '@testing-library/jest-dom';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import DataManagementSettings from './DataManagementSettings';
import type { DataImportResult } from '../../../shared/data-transfer';

const samplePreview: DataImportResult = {
  valid: true,
  dry_run: true,
  schema_version: 1,
  exported_at: '2026-12-28T10:00:00Z',
  conflict_strategy: 'merge',
  summary: {
    settings: { applied: ['profile', 'intervals'], skipped: [] },
    conversations: { added: 2, merged: 1, skipped: 0, overwritten: 0 },
    memory: {
      user_memory: 'merged',
      evolved_memory: 'skipped',
      observations: { added: 4, skipped: 1 },
      propositions: { added: 2, skipped: 0 },
      proposition_updates: { added: 1, skipped: 0 },
    },
  },
  warnings: [
    'Backup contains 2 redacted secret(s); existing local credentials are preserved.',
  ],
};

describe('DataManagementSettings', () => {
  test('exports user data and shows saved file path and summary', async () => {
    const invoke = jest.fn(async (channel: string) => {
      if (channel === 'export-user-data') {
        return {
          success: true,
          filePath: '/Users/ada/Downloads/coco-backup-2026-12-28.json',
          summary: {
            schema_version: 1,
            exported_at: '2026-12-28T10:00:00Z',
            redacted_secrets: true,
            redacted_secrets_count: 2,
            settings_sections: ['profile', 'intervals'],
            conversation_count: 3,
            observation_count: 5,
            proposition_count: 2,
            proposition_update_count: 1,
            has_user_memory: true,
            has_evolved_memory: false,
          },
        };
      }
      return {};
    });
    (window as any).electron = { ipcRenderer: { invoke } };

    render(<DataManagementSettings />);
    fireEvent.click(screen.getByRole('button', { name: 'Export data…' }));

    const status = await screen.findByRole('status');
    expect(status).toHaveTextContent('Export saved');
    expect(status).toHaveTextContent(
      '/Users/ada/Downloads/coco-backup-2026-12-28.json',
    );
    expect(status).toHaveTextContent('3 conversation(s)');
    expect(status).toHaveTextContent('Secrets redacted: 2');
  });

  test('validates selected backup, supports switching conflict strategy, and imports data', async () => {
    const onImported = jest.fn();
    const invoke = jest.fn(async (channel: string, payload?: any) => {
      if (channel === 'select-import-data-file') {
        const strategy = payload?.conflictStrategy ?? 'merge';
        return {
          valid: true,
          filePath: '/tmp/coco-backup.json',
          preview: {
            ...samplePreview,
            conflict_strategy: strategy,
            summary: {
              ...samplePreview.summary,
              conversations:
                strategy === 'overwrite'
                  ? { added: 0, merged: 0, skipped: 0, overwritten: 3 }
                  : samplePreview.summary.conversations,
            },
          },
        };
      }
      if (channel === 'import-user-data') {
        return {
          success: true,
          result: {
            ...samplePreview,
            dry_run: false,
            conflict_strategy: payload.conflictStrategy,
            summary: {
              ...samplePreview.summary,
              conversations:
                payload.conflictStrategy === 'overwrite'
                  ? { added: 0, merged: 0, skipped: 0, overwritten: 3 }
                  : samplePreview.summary.conversations,
            },
          },
        };
      }
      return {};
    });
    (window as any).electron = { ipcRenderer: { invoke } };

    render(<DataManagementSettings onImported={onImported} />);

    fireEvent.click(
      screen.getByRole('button', { name: 'Choose backup file…' }),
    );
    expect(
      await screen.findByText(/Backup validated \(Schema v1\)/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/2 new, 1 merged, 0 unchanged/i),
    ).toBeInTheDocument();

    // Switch conflict handling to overwrite and verify re-preview.
    fireEvent.click(screen.getByRole('radio', { name: /Overwrite existing/i }));
    await waitFor(() =>
      expect(invoke).toHaveBeenCalledWith('select-import-data-file', {
        filePath: '/tmp/coco-backup.json',
        conflictStrategy: 'overwrite',
      }),
    );
    expect(
      await screen.findByText(/3 will overwrite existing/i),
    ).toBeInTheDocument();

    // Confirm import.
    fireEvent.click(screen.getByRole('button', { name: 'Import data' }));
    await waitFor(() =>
      expect(invoke).toHaveBeenCalledWith('import-user-data', {
        filePath: '/tmp/coco-backup.json',
        conflictStrategy: 'overwrite',
      }),
    );
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Import complete (overwrite mode)',
    );
    expect(onImported).toHaveBeenCalledTimes(1);
  });

  test('displays validation error when an invalid or corrupt backup file is selected', async () => {
    const invoke = jest.fn(async () => ({
      valid: false,
      error: 'Unsupported schema_version 99. Supported versions: 1.',
      errors: ['Unsupported schema_version 99. Supported versions: 1.'],
    }));
    (window as any).electron = { ipcRenderer: { invoke } };

    render(<DataManagementSettings />);
    fireEvent.click(
      screen.getByRole('button', { name: 'Choose backup file…' }),
    );

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/Unsupported schema_version 99/i);
    expect(
      screen.queryByRole('button', { name: 'Import data' }),
    ).not.toBeInTheDocument();
  });
});
