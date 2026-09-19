import { useState, type FormEvent } from 'react'
import SearchPanel from './SearchPanel'
import type { ClickedStreetViewResult, RoadFeature } from '../services/api'
import type {
  IntelligenceDomain,
  IntelligenceMapCallbacks,
  IntelligenceQueryRequest,
} from '../types/intelligence'
import type { RoadClickLocation } from './GoogleStudyAreaMap'

type MajorView = 'urban' | 'property' | 'dashboards' | 'review'
type UrbanView =
  | 'assets'
  | 'road-condition'
  | 'accessibility'
  | 'infrastructure-condition'
  | 'gap-analysis'
  | 'maintenance'
  | 'field-verification'
type PropertyView =
  | 'characteristics'
  | 'commercial'
  | 'matching'
  | 'unmatched-commercial'
  | 'owner-aggregation'
type DashboardView = 'urban' | 'property' | 'review'

type IntelligenceWorkspaceProps = {
  selectedRoad: RoadFeature | null
  location: RoadClickLocation | null
  streetViewResult: ClickedStreetViewResult | null
  streetViewLoading: boolean
  selectionPending: boolean
  selectionNotice: string
  streetViewNotice: string
  onToggleRoadSelection: () => void
  onQueryRequest: (request: IntelligenceQueryRequest) => void
  mapCallbacks: IntelligenceMapCallbacks
}

const urbanCategories: Array<{ id: UrbanView; label: string; code: string }> = [
  { id: 'assets', label: 'Urban Assets', code: 'UA' },
  { id: 'road-condition', label: 'Road Condition', code: 'RC' },
  { id: 'accessibility', label: 'Accessibility', code: 'AC' },
  { id: 'infrastructure-condition', label: 'Infrastructure Condition', code: 'IC' },
  { id: 'gap-analysis', label: 'Infrastructure Gap Analysis', code: 'GA' },
  { id: 'maintenance', label: 'Maintenance', code: 'MT' },
  { id: 'field-verification', label: 'Field Verification', code: 'FV' },
]

const propertyCategories: Array<{ id: PropertyView; label: string }> = [
  { id: 'characteristics', label: 'Building Characteristics' },
  { id: 'commercial', label: 'Commercial Activity' },
  { id: 'matching', label: 'Property Record Matching' },
  { id: 'unmatched-commercial', label: 'Unmatched Commercial >2 Floors' },
  { id: 'owner-aggregation', label: 'Owner / Property Aggregation' },
]

const assetFilters = [
  ['TS', 'Traffic Signals'],
  ['EP', 'Electric Poles'],
  ['SL', 'Streetlights'],
  ['UI', 'Utility Infrastructure'],
  ['RF', 'Road Features'],
  ['DB', 'Dustbins'],
  ['SG', 'Signboards & Signage'],
] as const

const roadConditionFilters = [
  'Potholes',
  'Damaged Road Surface',
  'Road Surface Issues',
  'Damaged / Missing Curbs',
  'Faded Road Markings',
  'Other Visible Road Issues',
]

const accessibilityFilters = [
  'Sidewalk / Footpath',
  'Missing Visible Footpath',
  'Pedestrian Crossing',
  'Accessibility Ramp',
  'Pedestrian Infrastructure Issue',
  'Other Accessibility Features',
]

const conditionStatuses = [
  'Normal',
  'Potential Issue',
  'Obstructed',
  'Damaged',
  'Uncertain',
  'Review Required',
]

const reviewCategories = [
  'Property Discrepancies',
  'Low Confidence Detections',
  'Infrastructure Issues',
  'Road Issues',
  'Accessibility Observations',
  'Outdated Imagery',
  'Field Verification',
  'User Appeals',
]

function EmptyState({ title, text }: { title: string; text: string }) {
  return (
    <div className="intelligence-empty">
      <span aria-hidden="true">◇</span>
      <strong>{title}</strong>
      <p>{text}</p>
    </div>
  )
}

function FilterChips({ items }: { items: readonly string[] }) {
  const [selected, setSelected] = useState<string | null>(null)
  return (
    <div className="filter-chip-grid" aria-label="Prepared analysis filters">
      {items.map((item) => (
        <button
          aria-pressed={selected === item}
          className={selected === item ? 'is-active' : ''}
          key={item}
          onClick={() => setSelected((current) => current === item ? null : item)}
          type="button"
        >{item}</button>
      ))}
    </div>
  )
}

function SectionHeader({ eyebrow, title, text }: { eyebrow: string; title: string; text: string }) {
  return (
    <div className="module-heading">
      <span>{eyebrow}</span>
      <h2>{title}</h2>
      <p>{text}</p>
    </div>
  )
}

function SelectedRoadCard({
  road,
  location,
  result,
  loading,
  selectionPending,
  notice,
  onToggle,
}: {
  road: RoadFeature | null
  location: RoadClickLocation | null
  result: ClickedStreetViewResult | null
  loading: boolean
  selectionPending: boolean
  notice: string
  onToggle: () => void
}) {
  if (!road) {
    return (
      <div className="selected-feature-empty">
        <strong>Select a road on the map</strong>
        <p>Location, road attributes and Street View status will appear here.</p>
      </div>
    )
  }

  return (
    <div className="road-detail-card">
      <span>Selected location</span>
      <h3>{road.properties.street_name || 'Unnamed road'}</h3>
      <dl>
        <div><dt>Latitude</dt><dd>{location?.lat.toFixed(7) ?? '—'}</dd></div>
        <div><dt>Longitude</dt><dd>{location?.lng.toFixed(7) ?? '—'}</dd></div>
        <div><dt>Road type</dt><dd>{road.properties.road_type}</dd></div>
        <div><dt>Area / locality</dt><dd>{road.properties.area_character}</dd></div>
        <div>
          <dt>Street View</dt>
          <dd>
            {loading
              ? 'Checking location…'
              : result?.availability === 'available'
                ? 'Available'
                : result?.availability === 'unavailable'
                  ? 'Not available'
                  : 'Check unavailable'}
          </dd>
        </div>
        {result?.imagery_date && <div><dt>Imagery date</dt><dd>{result.imagery_date}</dd></div>}
      </dl>
      <button
        className="road-selection-button"
        disabled={selectionPending}
        onClick={onToggle}
        type="button"
      >
        {selectionPending
          ? 'Updating…'
          : road.properties.selected_for_analysis
            ? 'Remove from analysis streets'
            : 'Select for analysis'}
      </button>
      <p className="road-selection-notice" aria-live="polite">{notice}</p>
      <small>Independent road reference: OpenStreetMap / ODbL</small>
    </div>
  )
}

function UrbanPanel({ view }: { view: UrbanView }) {
  const [selectedAsset, setSelectedAsset] = useState<string | null>(null)
  if (view === 'assets') {
    return (
      <>
        <SectionHeader
          eyebrow="Public realm observations"
          title="Urban Assets"
          text="Filter future geolocated asset observations by type. No detections are available yet."
        />
        <div className="asset-filter-grid">
          {assetFilters.map(([code, label]) => (
            <button
              aria-pressed={selectedAsset === label}
              className={selectedAsset === label ? 'is-active' : ''}
              key={label}
              onClick={() => setSelectedAsset((current) => current === label ? null : label)}
              type="button"
            >
              <i aria-hidden="true">{code}</i><span>{label}</span>
            </button>
          ))}
        </div>
        <EmptyState title="No urban analysis available yet" text="Run analysis later to detect and geolocate urban assets." />
      </>
    )
  }

  if (view === 'road-condition') {
    return (
      <>
        <SectionHeader eyebrow="Street-level observations" title="Road Condition" text="Prepared for visible road-surface, curb and marking observations." />
        <FilterChips items={roadConditionFilters} />
        <EmptyState title="No road-condition analysis yet" text="Future results will include location, street, confidence, condition, evidence and timestamp." />
      </>
    )
  }

  if (view === 'accessibility') {
    return (
      <>
        <SectionHeader eyebrow="Pedestrian infrastructure" title="Accessibility" text="Observation-based review of visible pedestrian and accessibility features." />
        <FilterChips items={accessibilityFilters} />
        <div className="wording-note">Use: “No footpath detected in analyzed imagery” — not a claim that no footpath exists.</div>
        <EmptyState title="No accessibility observations" text="AI observations will be associated with locations, logical streets and review evidence." />
      </>
    )
  }

  if (view === 'infrastructure-condition') {
    return (
      <>
        <SectionHeader eyebrow="Asset condition observations" title="Infrastructure Condition" text="Prepared to extend asset detection with careful visible-condition observations." />
        <FilterChips items={conditionStatuses} />
        <EmptyState title="No condition observations" text="Streetlights, poles, signals and utilities will appear here after analysis." />
      </>
    )
  }

  if (view === 'gap-analysis') {
    return (
      <>
        <SectionHeader eyebrow="Street comparison" title="Infrastructure Gap Analysis" text="Compare analyzed streets using detected evidence without asserting physical absence." />
        <div className="prepared-query-list">
          <span>Streets without detected streetlights</span>
          <span>Streets with few detected streetlights</span>
          <span>Poles with no detected streetlights</span>
          <span>Pedestrian infrastructure observations</span>
        </div>
        <EmptyState title="Analysis required" text="Complete street-level analysis before comparing observation gaps." />
      </>
    )
  }

  if (view === 'maintenance') {
    return (
      <>
        <SectionHeader eyebrow="Review prioritization" title="Maintenance" text="Prepared to combine observations, condition, confidence, location and human review." />
        <FilterChips items={['Potential Maintenance Issues', 'High Priority Review', 'Medium Priority Review', 'Low Priority Review', 'Unverified']} />
        <EmptyState title="No maintenance observations" text="No automatic maintenance decisions are being made." />
      </>
    )
  }

  return (
    <>
      <SectionHeader eyebrow="Current evidence workflow" title="Field Verification" text="Compare Street View observations with reviewed, geotagged current evidence." />
      <div className="record-field-list">
        {['Street View Observation', 'Imagery Date', 'Field Verification Required', 'Geotagged Photo', 'Verification Status', 'Reviewer Notes'].map((field) => (
          <span key={field}>{field}<b>—</b></span>
        ))}
      </div>
      <EmptyState title="No field verification records" text="No photographs or image-comparison results have been created." />
    </>
  )
}

function PropertyPanel({ view }: { view: PropertyView }) {
  const [matchFilter, setMatchFilter] = useState('All')
  if (view === 'characteristics') {
    return (
      <>
        <SectionHeader eyebrow="Observed building evidence" title="Building Characteristics" text="Prepared for future building observations without creating inferred records." />
        <div className="record-field-list">
          {['Building / Property ID', 'Street', 'Location', 'Building Usage', 'Visible Floors', 'Building Type', 'Visible Signage', 'OCR Text', 'Commercial Indicators', 'Confidence', 'Evidence', 'Observation Date'].map((field) => (
            <span key={field}>{field}<b>—</b></span>
          ))}
        </div>
        <EmptyState title="No building analysis available yet" text="Building usage supports Residential, Commercial, Mixed Use and Unknown." />
      </>
    )
  }

  if (view === 'commercial') {
    return (
      <>
        <SectionHeader eyebrow="Visual evidence" title="Commercial Activity" text="Future signage, storefront and OCR observations will support—not prove—property usage analysis." />
        <FilterChips items={['Visible Signboards', 'Storefronts', 'Business Names / OCR', 'Commercial Indicators', 'Building–Business Association', 'Possible Commercial Property']} />
        <EmptyState title="No commercial observations" text="No OCR or commercial-usage inference has been performed." />
      </>
    )
  }

  if (view === 'matching') {
    return (
      <>
        <SectionHeader eyebrow="Record comparison" title="Property Record Matching" text="Prepared for geospatial association and reviewed cadastral/property comparison." />
        <div className="status-filter-row">
          {['All', 'Matched', 'Unmatched', 'Review Needed'].map((filter) => (
            <button
              aria-pressed={matchFilter === filter}
              className={matchFilter === filter ? 'is-active' : ''}
              key={filter}
              onClick={() => setMatchFilter(filter)}
              type="button"
            >{filter}</button>
          ))}
        </div>
        <EmptyState title="No property matching results available" text="Future results will clearly separate matched, unmatched and review-needed records." />
      </>
    )
  }

  if (view === 'unmatched-commercial') {
    return (
      <>
        <SectionHeader eyebrow="FarmwiseAI Task 5" title="Unmatched Commercial >2 Floors" text="Dedicated review for visually commercial buildings above two visible floors with no matching property record." />
        <div className="record-field-list compact">
          {['Building', 'Street', 'Location', 'Visible Floors', 'Usage', 'Match Status', 'Confidence', 'Evidence'].map((field) => (
            <span key={field}>{field}<b>—</b></span>
          ))}
        </div>
        <EmptyState title="No unmatched building results" text="Selecting a future result will focus its map location and open evidence and record comparison." />
      </>
    )
  }

  return (
    <>
      <SectionHeader eyebrow="Record relationships" title="Owner / Property Aggregation" text="Prepared for permitted owner-reference and multi-property queries." />
      <div className="prepared-query-list">
        <span>Owners with more than two properties</span>
        <span>Properties associated with a selected owner</span>
        <span>Unmatched properties for a selected street</span>
      </div>
      <EmptyState title="No ownership data loaded" text="No ownership information has been fabricated or displayed." />
    </>
  )
}

function KpiGrid({ labels }: { labels: string[] }) {
  return (
    <div className="kpi-grid">
      {labels.map((label) => <div key={label}><span>{label}</span><strong>—</strong></div>)}
    </div>
  )
}

function ChartGrid({ labels }: { labels: string[] }) {
  return (
    <div className="chart-grid">
      {labels.map((label) => (
        <button disabled key={label} type="button">
          <strong>{label}</strong><span>AI analysis will populate this chart.</span>
        </button>
      ))}
    </div>
  )
}

function DashboardPanel({ view }: { view: DashboardView }) {
  if (view === 'urban') {
    return (
      <>
        <SectionHeader eyebrow="Urban intelligence dashboard" title="Assets, Roads & Infrastructure" text="Street observations and public-realm intelligence only." />
        <KpiGrid labels={['Detected Assets', 'Streetlights', 'Electric Poles', 'Traffic Signals', 'Infrastructure Issues', 'Road Issues', 'Accessibility Observations', 'Review Required']} />
        <ChartGrid labels={['Assets by Type', 'Assets by Street', 'Infrastructure by Street', 'Road Issues by Street', 'Accessibility Observations by Street', 'Infrastructure Condition', 'Maintenance Priority', 'Street-Level Infrastructure Coverage']} />
      </>
    )
  }

  if (view === 'property') {
    return (
      <>
        <SectionHeader eyebrow="Building & property dashboard" title="Buildings, Records & Matching" text="A separate dashboard for building observations and property comparison." />
        <KpiGrid labels={['Total Buildings', 'Residential', 'Commercial', 'Mixed Use', 'Matched Properties', 'Unmatched Properties', 'Review Needed', 'Commercial >2 Floors Unmatched']} />
        <ChartGrid labels={['Buildings by Usage', 'Buildings by Visible Floors', 'Matched vs Unmatched', 'Properties by Street', 'Commercial Buildings by Street', 'Unmatched Buildings by Street', 'Review Status']} />
        <div className="interaction-note"><strong>Unmatched Buildings by Street</strong><span>Future chart selection → focus logical street → highlight unmatched buildings → open evidence and comparison.</span></div>
      </>
    )
  }

  return (
    <>
      <SectionHeader eyebrow="Review dashboard" title="Verification Workload" text="A cross-domain overview without mixing the source intelligence records." />
      <KpiGrid labels={['Pending Review', 'Needs Field Verification', 'Verified', 'Rejected', 'Resolved']} />
      <ChartGrid labels={['Review Items by Domain', 'Review Status', 'Field Verification Workload']} />
    </>
  )
}

function IntelligenceWorkspace({
  selectedRoad,
  location,
  streetViewResult,
  streetViewLoading,
  selectionPending,
  selectionNotice,
  streetViewNotice,
  onToggleRoadSelection,
  onQueryRequest,
  mapCallbacks,
}: IntelligenceWorkspaceProps) {
  const [majorView, setMajorView] = useState<MajorView>('urban')
  const [urbanView, setUrbanView] = useState<UrbanView>('assets')
  const [propertyView, setPropertyView] = useState<PropertyView>('characteristics')
  const [dashboardView, setDashboardView] = useState<DashboardView>('urban')
  const [query, setQuery] = useState('')
  const [queryNotice, setQueryNotice] = useState('No AI inference is performed in this workspace.')

  const submitQuery = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const normalized = query.trim()
    if (!normalized) {
      setQueryNotice('Enter a question to prepare a future intelligence request.')
      return
    }
    const preferredDomain: IntelligenceDomain | undefined = majorView === 'property'
      ? 'property'
      : majorView === 'review'
        ? 'review'
        : majorView === 'urban'
          ? 'urban'
          : undefined
    onQueryRequest({ query: normalized, preferredDomain })
    setQueryNotice('Query captured. The future query engine is not connected yet.')
  }

  const selectMajorView = (view: MajorView) => {
    setMajorView(view)
    if (view === 'urban' || view === 'property' || view === 'review') {
      mapCallbacks.onClearMapResults(view)
    }
  }

  return (
    <aside className="workspace-intelligence intelligence-workspace">
      <div className="intelligence-workspace__header">
        <span>Street Visuals 360</span>
        <h1>Urban &amp; Property Intelligence Workspace</h1>
      </div>

      <form className="workspace-query" onSubmit={submitQuery}>
        <label htmlFor="workspace-query">Ask Street Visuals 360</label>
        <div>
          <input
            id="workspace-query"
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Ask about streets, assets or properties..."
            type="text"
            value={query}
          />
          <button type="submit">Analyze</button>
        </div>
        <p aria-live="polite">{queryNotice}</p>
      </form>

      <nav className="major-workspace-nav" aria-label="Intelligence workspace">
        {([
          ['urban', 'Urban Intelligence'],
          ['property', 'Building & Property'],
          ['dashboards', 'Dashboards'],
          ['review', 'Review'],
        ] as const).map(([id, label]) => (
          <button
            aria-current={majorView === id ? 'page' : undefined}
            className={majorView === id ? 'is-active' : ''}
            key={id}
            onClick={() => selectMajorView(id)}
            type="button"
          >{label}</button>
        ))}
      </nav>

      <div className="intelligence-workspace__scroll">
        {majorView === 'urban' && (
          <>
            <div className="module-title-row"><div><span>Urban Intelligence</span><strong>Public realm &amp; street observations</strong></div><i>URBAN</i></div>
            <nav className="category-nav" aria-label="Urban Intelligence categories">
              {urbanCategories.map((category) => (
                <button
                  className={urbanView === category.id ? 'is-active' : ''}
                  key={category.id}
                  onClick={() => setUrbanView(category.id)}
                  type="button"
                ><i>{category.code}</i><span>{category.label}</span></button>
              ))}
            </nav>
            <section className="intelligence-module"><UrbanPanel view={urbanView} /></section>
            <section className="selected-map-context">
              <h2>Selected Map Context</h2>
              <SelectedRoadCard
                loading={streetViewLoading}
                location={location}
                notice={selectionNotice || streetViewNotice}
                onToggle={onToggleRoadSelection}
                result={streetViewResult}
                road={selectedRoad}
                selectionPending={selectionPending}
              />
            </section>
          </>
        )}

        {majorView === 'property' && (
          <>
            <div className="module-title-row"><div><span>Building &amp; Property Intelligence</span><strong>Buildings, records &amp; discrepancies</strong></div><i>PROPERTY</i></div>
            <div className="property-search"><SearchPanel compact /></div>
            <nav className="property-category-nav" aria-label="Building and Property Intelligence categories">
              {propertyCategories.map((category) => (
                <button className={propertyView === category.id ? 'is-active' : ''} key={category.id} onClick={() => setPropertyView(category.id)} type="button">{category.label}</button>
              ))}
            </nav>
            <section className="intelligence-module"><PropertyPanel view={propertyView} /></section>
          </>
        )}

        {majorView === 'dashboards' && (
          <>
            <div className="module-title-row"><div><span>Dashboards</span><strong>Choose a separate intelligence dashboard</strong></div><i>DASHBOARD</i></div>
            <nav className="dashboard-nav" aria-label="Dashboard choices">
              {([
                ['urban', 'Urban Dashboard'],
                ['property', 'Building & Property Dashboard'],
                ['review', 'Review Dashboard'],
              ] as const).map(([id, label]) => (
                <button className={dashboardView === id ? 'is-active' : ''} key={id} onClick={() => setDashboardView(id)} type="button">{label}</button>
              ))}
            </nav>
            <section className="intelligence-module dashboard-module"><DashboardPanel view={dashboardView} /></section>
          </>
        )}

        {majorView === 'review' && (
          <>
            <div className="module-title-row"><div><span>Review Center</span><strong>Human verification across intelligence domains</strong></div><i>REVIEW</i></div>
            <section className="intelligence-module">
              <SectionHeader eyebrow="Human review workspace" title="Review & Verification Center" text="Source domains remain separate while review-required items share one controlled workflow." />
              <div className="review-category-list">
                {reviewCategories.map((category) => <button disabled key={category} type="button"><span>{category}</span><b>—</b></button>)}
              </div>
              <div className="review-status-key">
                {['Pending Review', 'Verified', 'Rejected', 'Needs Field Verification', 'Resolved'].map((status) => <span key={status}>{status}</span>)}
              </div>
              <EmptyState title="No items require review" text="Future detections, discrepancies and field-verification tasks will appear here." />
            </section>
          </>
        )}

        <p className="inspector-footnote">No AI models are connected. Empty interfaces preserve separation between observed evidence, property records and human review.</p>
      </div>
    </aside>
  )
}

export default IntelligenceWorkspace
