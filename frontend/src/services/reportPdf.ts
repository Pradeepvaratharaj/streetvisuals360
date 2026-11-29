import logoUrl from '../assets/street-visuals-360-logo.png'
import type {
  BuildingObservation,
  SolarPotentialScan,
  UrbanAssetInventoryItem,
  UrbanAssetType,
} from './api'
import {
  buildingAirConditionerDetections,
  buildingUseForDisplay,
  matchesBuildingCharacteristic,
} from '../utils/buildingSightings'

export type ReportSection = 'urban' | 'building' | 'satellite'

export type ReportSnapshot = {
  studyAreaName: string
  analysisStreetName: string | null
  currentLocationName: string | null
  currentCoordinates: { latitude: number; longitude: number } | null
  urbanAssetObservations: UrbanAssetInventoryItem[]
  buildingObservations: BuildingObservation[]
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

function buildingKpis(observations: BuildingObservation[]): Array<[string, number | string]> {
  const streetCount = new Set(observations.map((item) => item.street_id).filter(Boolean)).size
  const averageConfidence = observations.length
    ? Math.round(observations.reduce((sum, item) => sum + item.confidence, 0) / observations.length * 100)
    : null
  const needsReview = observations.filter((item) => (
    item.confidence < 0.6
    || !['auto_verified', 'human_verified'].includes(item.review_status)
  )).length
  return [
    ['Buildings observed', observations.length],
    ['Streets covered', streetCount || 'Not available'],
    ['Average confidence', averageConfidence == null ? 'Not available' : `${averageConfidence}%`],
    ['Needs review', needsReview],
  ]
}

function buildingUseMetrics(observations: BuildingObservation[]): Array<[string, number]> {
  const counts = new Map<string, number>()
  observations.forEach((observation) => {
    const use = buildingUseForDisplay(observation) || 'unknown'
    counts.set(use, (counts.get(use) ?? 0) + 1)
  })
  const orderedUses = [
    ['residential', 'Residential'],
    ['commercial', 'Commercial'],
    ['mixed_use', 'Mixed use'],
    ['educational', 'Educational'],
    ['government', 'Public services'],
    ['religious', 'Religious'],
    ['industrial', 'Industrial'],
  ] as const
  const known = new Set(orderedUses.map(([use]) => use))
  const unclassified = [...counts.entries()]
    .filter(([use]) => !known.has(use as typeof orderedUses[number][0]))
    .reduce((total, [, count]) => total + count, 0)
  return [
    ...orderedUses.map(([use, label]) => [label, counts.get(use) ?? 0] as [string, number]),
    ['Unclassified', unclassified],
  ]
}

function buildingFloorMetrics(observations: BuildingObservation[]): Array<[string, number]> {
  return [1, 2, 3, 4].map((floor) => [
    `${floor} floor${floor === 1 ? '' : 's'}`,
    observations.filter((item) => item.visible_floors === floor).length,
  ] as [string, number]).concat([[
    '5+ floors',
    observations.filter((item) => (item.visible_floors ?? 0) >= 5).length,
  ]])
}

function confidenceMetrics<T extends { confidence: number }>(items: T[]): Array<[string, number]> {
  return [
    ['High (80%+)', items.filter((item) => item.confidence >= 0.8).length],
    ['Medium (60-79%)', items.filter((item) => item.confidence >= 0.6 && item.confidence < 0.8).length],
    ['Low (<60%)', items.filter((item) => item.confidence < 0.6).length],
  ]
}

function buildingPropertyMetrics(observations: BuildingObservation[]): Array<[string, number]> {
  const categories = [
    ['Residential', 'building-usage'],
    ['Commercial', 'commercial'],
    ['Residential + Commercial', 'mixed-use'],
    ['AC Condensing Unit', 'air-conditioner'],
    ['Educational', 'education'],
    ['Public Services', 'government-building'],
    ['Religious', 'religious-place'],
    ['Industrial', 'industry'],
    ['Visible Signage / OCR', 'ocr'],
  ] as const
  return categories.map(([label, characteristic]) => [
    label,
    characteristic === 'air-conditioner'
      ? observations.reduce((total, item) => total + buildingAirConditionerDetections(item).length, 0)
      : observations.filter((item) => matchesBuildingCharacteristic(item, characteristic)).length,
  ])
}

function urbanAssetMetrics(snapshot: ReportSnapshot): Array<[string, number]> {
  const counts = new Map<UrbanAssetType, number>(
    URBAN_ASSET_TYPES.map(({ type }) => [type, 0]),
  )
  snapshot.urbanAssetObservations.forEach((observation) => {
    counts.set(observation.asset_type, (counts.get(observation.asset_type) ?? 0) + 1)
  })
  return [
    ...URBAN_ASSET_TYPES.map(({ type, label }) => [label, counts.get(type) ?? 0] as [string, number]),
  ]
}

function urbanKpis(observations: UrbanAssetInventoryItem[]): Array<[string, number | string]> {
  const streets = new Set(observations.map((item) => item.street_name?.trim()).filter(Boolean)).size
  const averageConfidence = observations.length
    ? Math.round(observations.reduce((sum, item) => sum + item.confidence, 0) / observations.length * 100)
    : null
  return [
    ['Saved observations', observations.length],
    ['Streets represented', streets || 'Not available'],
    ['Average confidence', averageConfidence == null ? 'Not available' : `${averageConfidence}%`],
    ['Needs review', observations.filter((item) => (
      item.confidence < 0.6 || !['auto_verified', 'human_verified'].includes(item.review_status)
    )).length],
    ['Human verified', observations.filter((item) => item.review_status === 'human_verified').length],
    ['Evidence available', observations.filter((item) => item.panorama?.panorama_id).length],
  ]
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
    for (let index = 0; index < metrics.length; index += columns) {
      ensureSpace(cardHeight)
      metrics.slice(index, index + columns).forEach(([label, value], column) => {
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
      y += cardHeight + gap
    }
    y += 4
  }

  const addDashboardHeading = (title: string, subtitle: string) => {
    ensureSpace(15)
    pdf.setTextColor(...COLORS.navy)
    pdf.setFont('helvetica', 'bold')
    pdf.setFontSize(11)
    pdf.text(title, margin, y)
    pdf.setTextColor(...COLORS.muted)
    pdf.setFont('helvetica', 'normal')
    pdf.setFontSize(7.5)
    pdf.text(subtitle, margin, y + 5)
    y += 12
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
      const assetMetrics = urbanAssetMetrics(snapshot)
      addSectionHeading(SECTION_TITLES[section], 'Likely duplicate sightings are hidden heuristically; counts are not verified unique assets.')
      addDashboardHeading('Dashboard overview', 'KPIs and charts use the same saved-observation scope as the Urban Intelligence dashboard.')
      addMetricGrid(urbanKpis(snapshot.urbanAssetObservations))
      addBarSummary('Asset distribution', assetMetrics)
      addBarSummary('Confidence distribution', confidenceMetrics(snapshot.urbanAssetObservations))
      if (snapshot.urbanAssetObservations.length === 0) {
        addEmptyNotice('No saved urban asset observations are available for the current scope.')
      }
    }
    if (section === 'building') {
      addSectionHeading(SECTION_TITLES[section], 'Likely duplicate building sightings are hidden heuristically; counts are not verified unique buildings.')
      addDashboardHeading('Dashboard overview', 'KPIs and charts mirror the Building Intelligence overview for the selected report scope.')
      addMetricGrid(buildingKpis(snapshot.buildingObservations))
      addBarSummary('Building use distribution', buildingUseMetrics(snapshot.buildingObservations))
      addBarSummary('Floor distribution', buildingFloorMetrics(snapshot.buildingObservations))
      addBarSummary('Confidence distribution', confidenceMetrics(snapshot.buildingObservations))
      addBarSummary('Visible property features', buildingPropertyMetrics(snapshot.buildingObservations))
      if (snapshot.buildingObservations.length === 0) {
        addEmptyNotice('No building or property analysis data is available in the current dashboard.')
      }
    }
    if (section === 'satellite') {
      addSectionHeading(SECTION_TITLES[section], 'Satellite-based land and infrastructure dashboard.')
      addDashboardHeading('Dashboard overview', 'Solar Potential KPIs and distribution charts reflect the latest saved scan.')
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
        addBarSummary('Roof segment distribution', [
          ['1 segment', scan.buildings.filter((building) => building.roof_segment_count === 1).length],
          ['2 segments', scan.buildings.filter((building) => building.roof_segment_count === 2).length],
          ['3 segments', scan.buildings.filter((building) => building.roof_segment_count === 3).length],
          ['4+ segments', scan.buildings.filter((building) => building.roof_segment_count >= 4).length],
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
