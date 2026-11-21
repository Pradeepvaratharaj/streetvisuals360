import logoUrl from '../assets/street-visuals-360-logo.png'
import type {
  BuildingObservation,
  RoadReportData,
  SolarPotentialScan,
  UrbanAssetInventoryItem,
  UrbanAssetType,
} from './api'

export type ReportSection = 'urban' | 'building' | 'satellite' | 'street'

export type ReportSnapshot = {
  studyAreaName: string
  analysisStreetName: string | null
  currentLocationName: string | null
  currentCoordinates: { latitude: number; longitude: number } | null
  urbanAssetObservations: UrbanAssetInventoryItem[]
  buildingObservations: BuildingObservation[]
  streetRoadIds: number[]
  roadReportData: RoadReportData
  solarScan: SolarPotentialScan | null
}

const COLORS = {
  navy: [5, 48, 57] as const,
  green: [18, 123, 99] as const,
  mint: [232, 244, 239] as const,
  text: [42, 62, 66] as const,
  muted: [101, 121, 118] as const,
  line: [208, 221, 215] as const,
  white: [255, 255, 255] as const,
}

const SECTION_TITLES: Record<ReportSection, string> = {
  urban: 'Urban Asset Intelligence',
  building: 'Building and Property Intelligence',
  satellite: 'Satellite Intelligence',
  street: 'Street-wise Analysis',
}

const URBAN_ASSET_TYPES: Array<{ type: UrbanAssetType; label: string }> = [
  { type: 'road_sign', label: 'Road Signs' },
  { type: 'electric_pole', label: 'Electric Poles' },
  { type: 'street_light', label: 'Street Lights' },
  { type: 'transformer', label: 'Transformers' },
  { type: 'dustbin', label: 'Dustbins' },
  { type: 'street_board', label: 'Street & Name Boards' },
]

function loadImageDataUrl(source: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => {
      const canvas = document.createElement('canvas')
      const maximumSize = 256
      const scale = Math.min(1, maximumSize / Math.max(image.naturalWidth, image.naturalHeight))
      canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
      canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
      const context = canvas.getContext('2d')
      if (!context) {
        reject(new Error('Report logo could not be prepared.'))
        return
      }
      context.drawImage(image, 0, 0, canvas.width, canvas.height)
      resolve(canvas.toDataURL('image/png'))
    }
    image.onerror = () => reject(new Error('Report logo could not be loaded.'))
    image.src = source
  })
}

function buildingMetrics(observations: BuildingObservation[]): Array<[string, number]> {
  const uses = new Map<string, number>()
  observations.forEach((observation) => {
    const use = observation.building_use || 'unknown'
    uses.set(use, (uses.get(use) ?? 0) + 1)
  })
  return [
    ['Building Sightings', observations.length],
    ['AC Condensing Unit Sightings', observations.reduce((total, observation) => {
      const detections = observation.attributes.air_conditioners
      return total + (Array.isArray(detections) ? detections.length : 0)
    }, 0)],
    ...[...uses.entries()]
      .sort(([first], [second]) => first.localeCompare(second))
      .map(([use, count]) => [
        use.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase()),
        count,
      ] as [string, number]),
    ['Review Needed', observations.filter((item) => item.review_status === 'needs_review').length],
  ]
}

function urbanMetrics(snapshot: ReportSnapshot): Array<[string, number]> {
  const counts = new Map<UrbanAssetType, number>(
    URBAN_ASSET_TYPES.map(({ type }) => [type, 0]),
  )
  snapshot.urbanAssetObservations.forEach((observation) => {
    counts.set(observation.asset_type, (counts.get(observation.asset_type) ?? 0) + 1)
  })
  return [
    ['Detected Assets', snapshot.urbanAssetObservations.length],
    ...URBAN_ASSET_TYPES.map(({ type, label }) => [label, counts.get(type) ?? 0] as [string, number]),
  ]
}

type StreetSummary = {
  street: string
  urbanAssets: number
  counts: number[]
  buildings: number
  commercialBuildings: number
  solarPotentialBuildings: number | null
}

function normalizeStreetName(value: string): string {
  return value
    .toLocaleLowerCase()
    .replace(/\bcrs\b/g, 'cross')
    .replace(/\bst\.?$/g, 'street')
    .replace(/\brd\.?$/g, 'road')
    .replace(/\s+/g, ' ')
    .trim()
}

function streetSummaries(snapshot: ReportSnapshot): StreetSummary[] {
  const roads = new Map<number, {
    counts: Map<UrbanAssetType, number>
    buildings: number
    commercialBuildings: number
  }>()
  const ensureRoad = (roadId: number) => {
    let summary = roads.get(roadId)
    if (!summary) {
      summary = {
        counts: new Map(URBAN_ASSET_TYPES.map(({ type }) => [type, 0])),
        buildings: 0,
        commercialBuildings: 0,
      }
      roads.set(roadId, summary)
    }
    return summary
  }

  snapshot.streetRoadIds.forEach(ensureRoad)
  snapshot.urbanAssetObservations.forEach((observation) => {
    if (observation.road_id == null) return
    const summary = ensureRoad(observation.road_id)
    summary.counts.set(
      observation.asset_type,
      (summary.counts.get(observation.asset_type) ?? 0) + 1,
    )
  })
  snapshot.buildingObservations.forEach((observation) => {
    if (observation.road_id == null) return
    const summary = ensureRoad(observation.road_id)
    summary.buildings += 1
    if (observation.building_use === 'commercial' || observation.building_use === 'mixed_use') {
      summary.commercialBuildings += 1
    }
  })
  const roadLabels = new Map(
    snapshot.roadReportData.labels.map((label) => [label.road_id, label]),
  )
  const solarCounts = new Map(
    snapshot.roadReportData.solar_counts.map((count) => [
      count.road_id,
      count.solar_potential_buildings,
    ]),
  )
  const streets = new Map<string, StreetSummary>()
  roads.forEach((summary, roadId) => {
    const label = roadLabels.get(roadId)
    const streetName = label?.street_name?.trim() || ''
    const locality = label?.locality?.trim() || ''
    const displayName = streetName
      ? locality ? `${streetName}-${locality}` : streetName
      : `Road ${roadId} (street name unavailable)`
    const key = streetName
      ? `${normalizeStreetName(streetName)}|${normalizeStreetName(locality)}`
      : `road:${roadId}`
    const row: StreetSummary = {
      street: displayName,
      urbanAssets: URBAN_ASSET_TYPES.reduce(
        (total, { type }) => total + (summary.counts.get(type) ?? 0),
        0,
      ),
      counts: URBAN_ASSET_TYPES.map(({ type }) => summary.counts.get(type) ?? 0),
      buildings: summary.buildings,
      commercialBuildings: summary.commercialBuildings,
      solarPotentialBuildings: snapshot.solarScan?.status === 'completed'
        ? solarCounts.get(roadId) ?? 0
        : null,
    }
    const current = streets.get(key)
    if (!current) {
      streets.set(key, row)
      return
    }
    if (row.street.length > current.street.length) current.street = row.street
    current.urbanAssets += row.urbanAssets
    current.counts = current.counts.map((count, index) => count + row.counts[index])
    current.buildings += row.buildings
    current.commercialBuildings += row.commercialBuildings
    if (current.solarPotentialBuildings != null && row.solarPotentialBuildings != null) {
      current.solarPotentialBuildings += row.solarPotentialBuildings
    }
  })
  return [...streets.values()]
    .sort((first, second) => first.street.localeCompare(second.street))
}

export async function downloadStreetVisualsReport(
  sections: ReportSection[],
  snapshot: ReportSnapshot,
): Promise<void> {
  const { jsPDF } = await import('jspdf')
  const logo = await loadImageDataUrl(logoUrl)
  const pdf = new jsPDF({ unit: 'mm', format: 'a4', orientation: 'portrait' })
  const pageWidth = pdf.internal.pageSize.getWidth()
  const pageHeight = pdf.internal.pageSize.getHeight()
  const margin = 16
  const contentWidth = pageWidth - margin * 2
  let y = 16

  const addPage = () => {
    pdf.addPage()
    y = 18
  }

  const ensureSpace = (height: number) => {
    if (y + height > pageHeight - 18) addPage()
  }

  const addSectionHeading = (title: string, description: string) => {
    ensureSpace(25)
    pdf.setFillColor(...COLORS.navy)
    pdf.roundedRect(margin, y, contentWidth, 18, 3, 3, 'F')
    pdf.setTextColor(...COLORS.white)
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(13)
    pdf.text(title, margin + 6, y + 7)
    pdf.setFont('helvetica', 'normal')
    pdf.setFontSize(8)
    pdf.text(description, margin + 6, y + 13)
    y += 24
  }

  const addMetricGrid = (metrics: Array<[string, number | string]>) => {
    const columns = 3
    const gap = 4
    const cardWidth = (contentWidth - gap * (columns - 1)) / columns
    const cardHeight = 22
    metrics.forEach(([label, value], index) => {
      if (index > 0 && index % columns === 0) y += cardHeight + gap
      ensureSpace(cardHeight)
      const column = index % columns
      const x = margin + column * (cardWidth + gap)
      pdf.setFillColor(...COLORS.mint)
      pdf.setDrawColor(...COLORS.line)
      pdf.roundedRect(x, y, cardWidth, cardHeight, 2.5, 2.5, 'FD')
      pdf.setTextColor(...COLORS.muted)
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(7.5)
      pdf.text(label, x + 4, y + 7)
      pdf.setTextColor(...COLORS.navy)
      pdf.setFont('helvetica', 'bold')
      pdf.setFontSize(15)
      pdf.text(String(value), x + 4, y + 17)
    })
    y += cardHeight + 8
  }

  const addBarSummary = (title: string, metrics: Array<[string, number]>) => {
    ensureSpace(18 + metrics.length * 9)
    pdf.setTextColor(...COLORS.navy)
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(10)
    pdf.text(title, margin, y)
    y += 6
    const maximum = Math.max(1, ...metrics.map(([, value]) => value))
    metrics.forEach(([label, value]) => {
      pdf.setTextColor(...COLORS.text)
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(7.5)
      pdf.text(label, margin, y + 4)
      pdf.setFillColor(235, 241, 238)
      pdf.roundedRect(margin + 44, y, contentWidth - 56, 5, 1.5, 1.5, 'F')
      if (value > 0) {
        pdf.setFillColor(...COLORS.green)
        pdf.roundedRect(margin + 44, y, (contentWidth - 56) * value / maximum, 5, 1.5, 1.5, 'F')
      }
      pdf.setTextColor(...COLORS.navy)
      pdf.setFont('helvetica', 'bold')
      pdf.text(String(value), pageWidth - margin, y + 4, { align: 'right' })
      y += 9
    })
    y += 5
  }

  const addEmptyNotice = (message: string) => {
    ensureSpace(24)
    pdf.setFillColor(247, 249, 248)
    pdf.setDrawColor(...COLORS.line)
    pdf.roundedRect(margin, y, contentWidth, 20, 2.5, 2.5, 'FD')
    pdf.setTextColor(...COLORS.muted)
    pdf.setFont('helvetica', 'normal')
    pdf.setFontSize(9)
    pdf.text(message, margin + 5, y + 12)
    y += 27
  }

  const addStreetWiseSummary = () => {
    const summaries = streetSummaries(snapshot)
    addSectionHeading(
      SECTION_TITLES.street,
      'Street names aggregate their covered road segments. Solar buildings match the nearest covered road within 50 m; - means no completed scan.',
    )
    if (summaries.length === 0) {
      addEmptyNotice('No roads with Street View coverage are available for this report.')
      return
    }

    const columns = [
      { label: 'Road and locality', width: 47 },
      { label: 'Urban', width: 12 },
      { label: 'Signs', width: 11 },
      { label: 'Poles', width: 11 },
      { label: 'Lights', width: 11 },
      { label: 'Bins', width: 10 },
      { label: 'Boards', width: 12 },
      { label: 'Buildings', width: 14 },
      { label: 'Comm.', width: 14 },
      { label: 'Solar potential', width: contentWidth - 142 },
    ]
    const drawTableHeader = () => {
      pdf.setFillColor(...COLORS.navy)
      pdf.roundedRect(margin, y, contentWidth, 8, 1.5, 1.5, 'F')
      pdf.setFont('helvetica', 'bold')
      pdf.setFontSize(6.5)
      pdf.setTextColor(...COLORS.white)
      let x = margin
      columns.forEach((column, index) => {
        const align = index === 0 ? 'left' : 'center'
        pdf.text(
          column.label,
          align === 'left' ? x + 2 : x + column.width / 2,
          y + 5.2,
          { align },
        )
        x += column.width
      })
      y += 8
    }

    drawTableHeader()
    summaries.forEach((summary, index) => {
    const streetLines = pdf.splitTextToSize(summary.street, columns[0].width - 4)
    const rowHeight = Math.max(8, streetLines.length * 3 + 2)
    if (y + rowHeight > pageHeight - 18) {
        addPage()
        addSectionHeading(
          `${SECTION_TITLES.street} (continued)`,
          'Street names aggregate their covered road segments. Solar buildings match the nearest covered road within 50 m; - means no completed scan.',
        )
        drawTableHeader()
      }
      if (index % 2 === 0) pdf.setFillColor(...COLORS.mint)
      else pdf.setFillColor(...COLORS.white)
      pdf.roundedRect(margin, y, contentWidth, rowHeight, 1, 1, 'F')
      pdf.setFont('helvetica', 'normal')
      pdf.setFontSize(5.8)
      pdf.setTextColor(...COLORS.text)
      let x = margin
      const cells = [
        streetLines,
        String(summary.urbanAssets),
        ...summary.counts.map(String),
        String(summary.buildings),
        String(summary.commercialBuildings),
        summary.solarPotentialBuildings == null
          ? '-'
          : String(summary.solarPotentialBuildings),
      ]
      cells.forEach((value, cellIndex) => {
        const align = cellIndex === 0 ? 'left' : 'center'
        pdf.text(
          value,
          align === 'left' ? x + 2 : x + columns[cellIndex].width / 2,
          y + (cellIndex === 0 ? 3.5 : 5.2),
          { align },
        )
        x += columns[cellIndex].width
      })
      y += rowHeight + 1
    })
    y += 5
  }

  pdf.addImage(logo, 'PNG', margin, y, 23, 23)
  pdf.setTextColor(...COLORS.navy)
  pdf.setFont('helvetica', 'bold')
  pdf.setFontSize(20)
  pdf.text('Street Visuals 360', margin + 30, y + 8)
  pdf.setFontSize(13)
  pdf.text('Intelligence Report', margin + 30, y + 16)
  pdf.setTextColor(...COLORS.muted)
  pdf.setFont('helvetica', 'normal')
  pdf.setFontSize(8)
  pdf.text(`Generated ${new Date().toLocaleString()}`, pageWidth - margin, y + 8, { align: 'right' })
  pdf.text('FarmwiseAI study-area intelligence workspace', pageWidth - margin, y + 15, { align: 'right' })
  y += 30
  pdf.setDrawColor(...COLORS.green)
  pdf.setLineWidth(0.7)
  pdf.line(margin, y, pageWidth - margin, y)
  y += 8

  pdf.setFillColor(247, 249, 248)
  pdf.setDrawColor(...COLORS.line)
  pdf.roundedRect(margin, y, contentWidth, 34, 3, 3, 'FD')
  pdf.setTextColor(...COLORS.muted)
  pdf.setFontSize(7)
  pdf.text('REPORT SCOPE', margin + 5, y + 7)
  pdf.setTextColor(...COLORS.navy)
  pdf.setFont('helvetica', 'bold')
  pdf.setFontSize(10)
  pdf.text(snapshot.analysisStreetName ?? snapshot.currentLocationName ?? snapshot.studyAreaName, margin + 5, y + 15)
  pdf.setFont('helvetica', 'normal')
  pdf.setTextColor(...COLORS.text)
  pdf.setFontSize(8)
  pdf.text(`Study area: ${snapshot.studyAreaName}`, margin + 5, y + 23)
  const coordinates = snapshot.currentCoordinates
    ? `${snapshot.currentCoordinates.latitude.toFixed(6)}, ${snapshot.currentCoordinates.longitude.toFixed(6)}`
    : 'Not selected'
  pdf.text(`Current Street View location: ${coordinates}`, margin + 5, y + 29)
  y += 42

  for (const section of sections) {
    if (section === 'urban') {
      const metrics = urbanMetrics(snapshot)
      addSectionHeading(SECTION_TITLES[section], 'Likely duplicate sightings are hidden heuristically; counts are not verified unique assets.')
      addMetricGrid(metrics)
      addBarSummary('Assets by type', metrics.slice(1))
      if (snapshot.urbanAssetObservations.length === 0) {
        addEmptyNotice('No saved urban asset observations are available for the current scope.')
      }
    }
    if (section === 'building') {
      const metrics = buildingMetrics(snapshot.buildingObservations)
      addSectionHeading(SECTION_TITLES[section], 'Likely duplicate building sightings are hidden heuristically; counts are not verified unique buildings.')
      addMetricGrid(metrics)
      addBarSummary('Buildings by detected use', metrics.slice(1, -1))
      if (metrics[0][1] === 0) {
        addEmptyNotice('No building or property analysis data is available in the current dashboard.')
      }
    }
    if (section === 'satellite') {
      addSectionHeading(SECTION_TITLES[section], 'Satellite-based land and infrastructure dashboard.')
      const scan = snapshot.solarScan
      if (scan?.status === 'completed') {
        const totalCapacity = scan.buildings.reduce(
          (total, building) => total + building.estimated_capacity_kw,
          0,
        )
        const totalBimonthlyGeneration = scan.buildings.reduce(
          (total, building) => total + (building.estimated_monthly_generation_kwh * 2),
          0,
        )
        addMetricGrid([
          ['Buildings Checked', scan.total_buildings],
          ['Solar Potential', scan.potential_buildings],
          ['Unavailable', scan.unavailable_buildings],
          ['Failed', scan.failed_buildings],
          ['Estimated Capacity', `${totalCapacity.toFixed(1)} kW`],
          ['Bi-monthly Generation', `${Math.round(totalBimonthlyGeneration)} units/2 months`],
        ])
        addBarSummary('Solar potential by building use', [
          ['Residential', scan.buildings.filter((building) => building.building_type === 'residential').length],
          ['Commercial', scan.buildings.filter((building) => building.building_type === 'commercial').length],
          ['Unknown', scan.buildings.filter((building) => building.building_type === 'unknown').length],
        ])
      } else {
        addMetricGrid([
          ['Scan Status', scan?.status.replaceAll('_', ' ') ?? 'Not started'],
          ['Buildings Checked', scan?.completed_buildings ?? 0],
          ['Potential Found', scan?.potential_buildings ?? 0],
        ])
        addEmptyNotice(
          scan?.error ?? 'No completed Solar Potential scan is available for this report scope.',
        )
      }
    }
    if (section === 'street') {
      addStreetWiseSummary()
    }
  }

  const pageCount = pdf.getNumberOfPages()
  for (let page = 1; page <= pageCount; page += 1) {
    pdf.setPage(page)
    pdf.setDrawColor(...COLORS.line)
    pdf.line(margin, pageHeight - 13, pageWidth - margin, pageHeight - 13)
    pdf.setTextColor(...COLORS.muted)
    pdf.setFont('helvetica', 'normal')
    pdf.setFontSize(7)
    pdf.text('Street Visuals 360 - generated from the current dashboard state', margin, pageHeight - 7)
    pdf.text(`Page ${page} of ${pageCount}`, pageWidth - margin, pageHeight - 7, { align: 'right' })
  }

  const timestamp = new Date().toISOString().replaceAll(':', '-').replace(/\.\d{3}Z$/, 'Z')
  pdf.save(`street-visuals-360-report-${timestamp}.pdf`)
}
