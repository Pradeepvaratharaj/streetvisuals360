import { useEffect, useState } from 'react'
import type { ReportSection } from '../services/reportPdf'

type DownloadReportDialogProps = {
  open: boolean
  downloading: boolean
  error: string
  onClose: () => void
  onDownload: (sections: ReportSection[]) => Promise<void>
}

const REPORT_OPTIONS: Array<{
  id: ReportSection
  label: string
  description: string
}> = [
  {
    id: 'urban',
    label: 'Urban Asset',
    description: 'Saved asset counts, current scope and available urban observations.',
  },
  {
    id: 'building',
    label: 'Building Property',
    description: 'Building characteristics and property dashboard information.',
  },
  {
    id: 'satellite',
    label: 'Satellite',
    description: 'Solar-potential findings and estimated generation from the latest scan.',
  },
  {
    id: 'street',
    label: 'Street-wise Analysis',
    description: 'Urban assets and building sightings grouped by street.',
  },
]

function DownloadReportDialog({
  open,
  downloading,
  error,
  onClose,
  onDownload,
}: DownloadReportDialogProps) {
  const [selected, setSelected] = useState<ReportSection[]>([
    'urban',
    'building',
    'satellite',
    'street',
  ])
  const [step, setStep] = useState<'select' | 'review'>('select')

  useEffect(() => {
    if (!open) return
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !downloading) onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [downloading, onClose, open])

  if (!open) return null

  const toggleSection = (section: ReportSection) => {
    setSelected((current) => current.includes(section)
      ? current.filter((item) => item !== section)
      : [...current, section])
  }

  return (
    <div className="report-dialog-backdrop" role="presentation" onMouseDown={() => !downloading && onClose()}>
      <section
        aria-labelledby="report-dialog-title"
        aria-modal="true"
        className="report-dialog"
        onMouseDown={(event) => event.stopPropagation()}
        role="dialog"
      >
        <header>
          <div>
            <span>Street Visuals 360</span>
            <h2 id="report-dialog-title">Download Report</h2>
          </div>
          <button aria-label="Close report dialog" disabled={downloading} onClick={onClose} type="button">×</button>
        </header>

        {step === 'select' ? (
          <>
            <p className="report-dialog__intro">Select the dashboard information to include in the PDF.</p>
            <div className="report-checklist">
              {REPORT_OPTIONS.map((option) => (
                <label className={selected.includes(option.id) ? 'is-selected' : ''} key={option.id}>
                  <input
                    checked={selected.includes(option.id)}
                    onChange={() => toggleSection(option.id)}
                    type="checkbox"
                  />
                  <span>
                    <strong>{option.label}</strong>
                    <small>{option.description}</small>
                  </span>
                </label>
              ))}
            </div>
            <footer>
              <button className="report-button report-button--secondary" onClick={onClose} type="button">Cancel</button>
              <button
                className="report-button report-button--primary"
                disabled={selected.length === 0}
                onClick={() => setStep('review')}
                type="button"
              >
                Next
              </button>
            </footer>
          </>
        ) : (
          <>
            <p className="report-dialog__intro">Your PDF will include:</p>
            <ul className="report-review-list">
              {REPORT_OPTIONS.filter((option) => selected.includes(option.id)).map((option) => (
                <li key={option.id}>{option.label}</li>
              ))}
            </ul>
            <p className="report-dialog__note">
              The report uses the information currently available in the dashboard. Empty modules are identified clearly.
            </p>
            {error && <p className="report-dialog__error" role="alert">{error}</p>}
            <footer>
              <button
                className="report-button report-button--secondary"
                disabled={downloading}
                onClick={() => setStep('select')}
                type="button"
              >
                Back
              </button>
              <button
                className="report-button report-button--primary"
                disabled={downloading}
                onClick={() => void onDownload(selected)}
                type="button"
              >
                {downloading ? 'Preparing PDF...' : 'Download PDF'}
              </button>
            </footer>
          </>
        )}
      </section>
    </div>
  )
}

export default DownloadReportDialog
