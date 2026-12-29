import { useState } from 'react';
import type {
  ConflictStrategy,
  DataExportSummary,
  DataImportResult,
  ExportUserDataResponse,
  ImportUserDataResponse,
  SelectImportFileResponse,
} from '../../../shared/data-transfer';
import './Settings.css';

interface Props {
  // eslint-disable-next-line react/require-default-props
  onImported?: () => void | Promise<void>;
}

function formatTimestamp(iso?: string | null): string {
  if (!iso) return 'Unknown date';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString();
}

function formatMemoryStatus(status: string): string {
  switch (status) {
    case 'added':
      return 'Added';
    case 'merged':
      return 'Merged';
    case 'overwritten':
      return 'Overwritten';
    default:
      return 'Unchanged';
  }
}

export default function DataManagementSettings({
  onImported = undefined,
}: Props) {
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');
  const [exportResult, setExportResult] = useState<{
    filePath: string;
    summary?: DataExportSummary;
  } | null>(null);

  const [conflictStrategy, setConflictStrategy] =
    useState<ConflictStrategy>('merge');
  const [validating, setValidating] = useState(false);
  const [importing, setImporting] = useState(false);
  const [selectedFile, setSelectedFile] = useState('');
  const [preview, setPreview] = useState<DataImportResult | null>(null);
  const [importError, setImportError] = useState('');
  const [importErrors, setImportErrors] = useState<string[]>([]);
  const [importResult, setImportResult] = useState<DataImportResult | null>(
    null,
  );

  const handleExport = async () => {
    setExporting(true);
    setExportError('');
    setExportResult(null);
    try {
      const resp = (await window.electron?.ipcRenderer.invoke(
        'export-user-data',
      )) as ExportUserDataResponse | undefined;
      if (resp?.canceled) return;
      if (!resp?.success || !resp.filePath) {
        setExportError(resp?.error || 'Could not export user data.');
        return;
      }
      setExportResult({
        filePath: resp.filePath,
        summary: resp.summary,
      });
    } catch (err) {
      setExportError(
        err instanceof Error ? err.message : 'Could not export user data.',
      );
    } finally {
      setExporting(false);
    }
  };

  const runPreview = async (
    filePath?: string,
    strategy: ConflictStrategy = conflictStrategy,
  ) => {
    setValidating(true);
    setImportError('');
    setImportErrors([]);
    setImportResult(null);
    try {
      const resp = (await window.electron?.ipcRenderer.invoke(
        'select-import-data-file',
        { filePath, conflictStrategy: strategy },
      )) as SelectImportFileResponse | undefined;
      if (resp?.canceled) return;
      if (!resp?.valid || !resp.preview || !resp.filePath) {
        setSelectedFile(resp?.filePath || '');
        setPreview(null);
        setImportError(resp?.error || 'Backup file validation failed.');
        setImportErrors(resp?.errors ?? []);
        return;
      }
      setSelectedFile(resp.filePath);
      setPreview(resp.preview);
    } catch (err) {
      setPreview(null);
      setImportError(
        err instanceof Error ? err.message : 'Could not validate backup file.',
      );
    } finally {
      setValidating(false);
    }
  };

  const handleStrategyChange = async (next: ConflictStrategy) => {
    setConflictStrategy(next);
    if (selectedFile && preview) {
      await runPreview(selectedFile, next);
    }
  };

  const handleImport = async () => {
    if (!selectedFile) return;
    setImporting(true);
    setImportError('');
    setImportErrors([]);
    try {
      const resp = (await window.electron?.ipcRenderer.invoke(
        'import-user-data',
        {
          filePath: selectedFile,
          conflictStrategy,
        },
      )) as ImportUserDataResponse | undefined;
      if (!resp?.success || !resp.result) {
        setImportError(resp?.error || 'Could not import backup data.');
        setImportErrors(resp?.errors ?? []);
        return;
      }
      setImportResult(resp.result);
      setPreview(null);
      setSelectedFile('');
      await onImported?.();
    } catch (err) {
      setImportError(
        err instanceof Error ? err.message : 'Could not import backup data.',
      );
    } finally {
      setImporting(false);
    }
  };

  const handleCancelPreview = () => {
    setSelectedFile('');
    setPreview(null);
    setImportError('');
    setImportErrors([]);
  };

  return (
    <section
      className="workspace-settings-section data-management-settings"
      aria-labelledby="data-management-heading"
    >
      <h2 id="data-management-heading" className="settings-heading">
        Data management
      </h2>
      <p className="settings-note">
        Export or restore your Coco settings, preferences, interval
        configurations, conversation history, and memory/knowledge data as a
        versioned JSON backup.
      </p>

      <div className="data-transfer-card">
        <h3>Export user data</h3>
        <p className="settings-note">
          API keys, OAuth tokens, and credential files are automatically
          excluded or redacted before saving so secrets are not accidentally
          leaked.
        </p>
        <div className="data-transfer-actions">
          <button
            type="button"
            className="coco-button coco-button--primary"
            disabled={exporting}
            onClick={() => {
              handleExport();
            }}
          >
            {exporting ? 'Exporting…' : 'Export data…'}
          </button>
        </div>
        {exportError && (
          <p role="alert" className="settings-error">
            {exportError}
          </p>
        )}
        {exportResult && (
          <div role="status" className="data-transfer-feedback">
            <strong>Export saved</strong>
            <p className="data-transfer-path">{exportResult.filePath}</p>
            {exportResult.summary && (
              <ul className="data-transfer-summary-list">
                <li>
                  Schema v{exportResult.summary.schema_version} •{' '}
                  {exportResult.summary.settings_sections.length} settings
                  section(s)
                </li>
                <li>
                  {exportResult.summary.conversation_count} conversation(s)
                </li>
                <li>
                  {exportResult.summary.observation_count} observation(s),{' '}
                  {exportResult.summary.proposition_count} proposition(s),{' '}
                  {exportResult.summary.proposition_update_count} update(s)
                </li>
                {exportResult.summary.schema_version >= 2 && (
                  <li>
                    {exportResult.summary.session_count ?? 0} session(s),{' '}
                    {exportResult.summary.feedback_count ?? 0} feedback,{' '}
                    {exportResult.summary.personalization_signals_count ?? 0}{' '}
                    signal(s),{' '}
                    {exportResult.summary.screen_history_frames_count ?? 0}{' '}
                    screen frame(s)
                  </li>
                )}
                <li>
                  Secrets redacted:{' '}
                  {exportResult.summary.redacted_secrets_count}
                </li>
              </ul>
            )}
          </div>
        )}
      </div>

      <div className="data-transfer-card">
        <h3>Import user data</h3>
        <p className="settings-note">
          Choose a Coco JSON backup file to validate its schema version and
          preview changes before applying them.
        </p>
        <div className="data-transfer-actions">
          <button
            type="button"
            className="coco-button"
            disabled={validating || importing}
            onClick={() => {
              runPreview(undefined, conflictStrategy);
            }}
          >
            {validating ? 'Validating…' : 'Choose backup file…'}
          </button>
        </div>

        {importError && (
          <div role="alert" className="data-transfer-error-box">
            <strong>{importError}</strong>
            {importErrors.length > 1 && (
              <ul className="data-transfer-summary-list">
                {importErrors.map((msg) => (
                  <li key={msg}>{msg}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        {preview && (
          <div className="data-transfer-preview" aria-label="Import preview">
            <div className="data-transfer-preview-header">
              <strong>
                Backup validated (Schema v{preview.schema_version})
              </strong>
              <span className="settings-note">
                Exported {formatTimestamp(preview.exported_at)}
              </span>
            </div>
            <p className="data-transfer-path">{selectedFile}</p>

            <fieldset className="data-transfer-strategy">
              <legend>Conflict handling</legend>
              <label
                htmlFor="import-strategy-merge"
                className="data-transfer-radio"
              >
                <input
                  id="import-strategy-merge"
                  type="radio"
                  name="import-conflict-strategy"
                  value="merge"
                  checked={conflictStrategy === 'merge'}
                  disabled={validating || importing}
                  onChange={() => {
                    handleStrategyChange('merge');
                  }}
                />
                <span>
                  <strong>Merge &amp; deduplicate</strong> (Recommended) — keep
                  existing data and merge new items by ID.
                </span>
              </label>
              <label
                htmlFor="import-strategy-overwrite"
                className="data-transfer-radio"
              >
                <input
                  id="import-strategy-overwrite"
                  type="radio"
                  name="import-conflict-strategy"
                  value="overwrite"
                  checked={conflictStrategy === 'overwrite'}
                  disabled={validating || importing}
                  onChange={() => {
                    handleStrategyChange('overwrite');
                  }}
                />
                <span>
                  <strong>Overwrite existing data</strong> — replace local
                  settings, conversations, and knowledge with the backup (local
                  API credentials are still preserved).
                </span>
              </label>
            </fieldset>

            <ul className="data-transfer-summary-list">
              <li>
                Settings to apply:{' '}
                {preview.summary.settings.applied.length > 0
                  ? preview.summary.settings.applied.join(', ')
                  : 'None'}
              </li>
              <li>
                Conversations:{' '}
                {conflictStrategy === 'overwrite'
                  ? `${preview.summary.conversations.overwritten} will overwrite existing`
                  : `${preview.summary.conversations.added} new, ${preview.summary.conversations.merged} merged, ${preview.summary.conversations.skipped} unchanged`}
              </li>
              <li>
                Memory: user notes (
                {formatMemoryStatus(preview.summary.memory.user_memory)}),
                evolved notes (
                {formatMemoryStatus(preview.summary.memory.evolved_memory)})
              </li>
              <li>
                Knowledge: {preview.summary.memory.observations.added}{' '}
                observation(s), {preview.summary.memory.propositions.added}{' '}
                proposition(s),{' '}
                {preview.summary.memory.proposition_updates.added} update(s) to
                add ({preview.summary.memory.observations.skipped} obs /{' '}
                {preview.summary.memory.propositions.skipped} prop skipped)
              </li>
            </ul>

            {preview.warnings.length > 0 && (
              <div className="data-transfer-warnings">
                {preview.warnings.map((warning) => (
                  <p key={warning} className="settings-note">
                    {warning}
                  </p>
                ))}
              </div>
            )}

            <div className="data-transfer-actions">
              <button
                type="button"
                className="coco-button coco-button--primary"
                disabled={validating || importing}
                onClick={() => {
                  handleImport();
                }}
              >
                {importing ? 'Importing…' : 'Import data'}
              </button>
              <button
                type="button"
                className="coco-button"
                disabled={importing}
                onClick={handleCancelPreview}
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {importResult && (
          <div role="status" className="data-transfer-feedback">
            <strong>
              Import complete ({importResult.conflict_strategy} mode)
            </strong>
            <ul className="data-transfer-summary-list">
              <li>
                Settings updated:{' '}
                {importResult.summary.settings.applied.length > 0
                  ? importResult.summary.settings.applied.join(', ')
                  : 'None'}
              </li>
              <li>
                Conversations:{' '}
                {importResult.conflict_strategy === 'overwrite'
                  ? `${importResult.summary.conversations.overwritten} restored`
                  : `${importResult.summary.conversations.added} added, ${importResult.summary.conversations.merged} merged, ${importResult.summary.conversations.skipped} unchanged`}
              </li>
              <li>
                Knowledge: {importResult.summary.memory.observations.added}{' '}
                observation(s), {importResult.summary.memory.propositions.added}{' '}
                proposition(s),{' '}
                {importResult.summary.memory.proposition_updates.added}{' '}
                update(s) added
              </li>
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
