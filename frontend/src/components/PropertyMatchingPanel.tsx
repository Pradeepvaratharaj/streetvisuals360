import type {
  PropertyComparisonData,
  PropertyMatchStatus,
  PropertySearchContext,
} from '../types/intelligence'

export type PropertyResultFilter = 'all' | PropertyMatchStatus

type PropertyMatchingPanelProps = {
  context: PropertySearchContext | null
  comparison: PropertyComparisonData | null
  results: PropertyComparisonData[]
  activeFilter: PropertyResultFilter
  onFilterChange: (filter: PropertyResultFilter) => void
  onSelectResult: (result: PropertyComparisonData) => void
}

const statusLabels: Record<PropertyResultFilter, string> = {
  all: 'All',
  matched: 'Matched',
  unmatched: 'Unmatched',
  review_needed: 'Review Needed',
}

function displayStatus(value: string): string {
  return value.split('_').map((part) => (
    part.charAt(0).toUpperCase() + part.slice(1)
  )).join(' ')
}

function ComparisonRow({
  label,
  observed,
  recorded,
}: {
  label: string
  observed?: string | number | null
  recorded?: string | number | null
}) {
  if (observed == null && recorded == null) return null
  return (
    <div className="property-comparison-row">
      <strong>{label}</strong>
      <span>{observed ?? '—'}</span>
      <span>{recorded ?? '—'}</span>
    </div>
  )
}

function PropertyComparison({ data }: { data: PropertyComparisonData }) {
  const observedLocation = data.latitude != null && data.longitude != null
    ? `${data.latitude.toFixed(7)}, ${data.longitude.toFixed(7)}`
    : null
  const parcelLocation = data.parcelLatitude != null && data.parcelLongitude != null
    ? `${data.parcelLatitude.toFixed(7)}, ${data.parcelLongitude.toFixed(7)}`
    : null

  return (
    <article className="property-comparison-card">
      {(data.propertyId || data.buildingId || data.surveyNumber || data.street) && (
        <header>
          {data.propertyId && <div><span>Property</span><strong>{data.propertyId}</strong></div>}
          {data.buildingId && <div><span>Building</span><strong>{data.buildingId}</strong></div>}
          {data.surveyNumber && <div><span>Survey</span><strong>{data.surveyNumber}</strong></div>}
          {data.street && <div><span>Street</span><strong>{data.street}</strong></div>}
        </header>
      )}

      <div className="property-comparison-headings">
        <strong>Comparison</strong><span>Visual Observation</span><span>Property Record</span>
      </div>
      <ComparisonRow label="Usage" observed={data.observedUsage && displayStatus(data.observedUsage)} recorded={data.recordedUsage} />
      <ComparisonRow label="Floors" observed={data.observedFloors} recorded={data.recordedFloors} />
      <ComparisonRow label="Building Type" observed={data.buildingType} recorded={data.recordedBuildingType} />
      <ComparisonRow label="Location" observed={observedLocation} recorded={parcelLocation} />
      <ComparisonRow label="Signage / Reference" observed={data.signageText} recorded={data.referenceInformation} />

      {(data.matchStatus || data.matchConfidence != null || data.reviewStatus || data.evidence || data.observationDate) && (
        <dl className="property-match-summary">
          {data.matchStatus && <div><dt>Match Status</dt><dd data-status={data.matchStatus}>{displayStatus(data.matchStatus)}</dd></div>}
          {data.matchConfidence != null && <div><dt>Match Confidence</dt><dd>{Math.round(data.matchConfidence * 100)}%</dd></div>}
          {data.reviewStatus && <div><dt>Review Status</dt><dd>{displayStatus(data.reviewStatus)}</dd></div>}
          {data.evidence && <div><dt>Evidence</dt><dd>{data.evidence}</dd></div>}
          {data.observationDate && <div><dt>Observation Date</dt><dd>{data.observationDate}</dd></div>}
        </dl>
      )}
    </article>
  )
}

function PropertyMatchingPanel({
  context,
  comparison,
  results,
  activeFilter,
  onFilterChange,
  onSelectResult,
}: PropertyMatchingPanelProps) {
  const filteredResults = activeFilter === 'all'
    ? results
    : results.filter((result) => result.matchStatus === activeFilter)

  return (
    <section className="property-matching-section">
      <header><h2>Property Matching</h2><p>Compare visual observations with returned property records.</p></header>
      <div className="status-filter-row property-status-filters" aria-label="Property result filters">
        {(Object.keys(statusLabels) as PropertyResultFilter[]).map((filter) => (
          <button
            aria-pressed={activeFilter === filter}
            className={activeFilter === filter ? 'is-active' : ''}
            key={filter}
            onClick={() => onFilterChange(filter)}
            type="button"
          >{statusLabels[filter]}</button>
        ))}
      </div>

      {filteredResults.length > 0 && (
        <div className="property-result-list">
          {filteredResults.map((result, index) => (
            <button key={result.propertyId || result.buildingId || index} onClick={() => onSelectResult(result)} type="button">
              <strong>{result.propertyId || result.buildingId || result.surveyNumber}</strong>
              {result.street && <span>{result.street}</span>}
              {result.matchStatus && <small>{displayStatus(result.matchStatus)}</small>}
            </button>
          ))}
        </div>
      )}

      {!context && !comparison && (
        <div className="intelligence-empty compact-empty">
          <span aria-hidden="true">◇</span>
          <strong>Select or search for a property to view record comparison.</strong>
          <p>Location, Survey Number, Patta, ULPIN and Shop Name searches will establish the current property context.</p>
        </div>
      )}

      {context && !comparison && (
        <div className="property-context-empty">
          <span>Current search context</span>
          <strong>{context.mode}: {context.query}</strong>
          <p>No property or matching data has been returned for this search.</p>
        </div>
      )}

      {comparison && <PropertyComparison data={comparison} />}
    </section>
  )
}

export default PropertyMatchingPanel
