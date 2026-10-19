import logoUrl from '../assets/street-visuals-360-logo.png'
import type {
  PreAiObservation,
  UrbanAssetCategoryCounts,
} from './api'

export type ReportSection = 'urban' | 'building' | 'satellite'

export type ReportSnapshot = {
  studyAreaName: string
  analysisStreetName: string | null
  currentLocationName: string | null
  currentCoordinates: { latitude: number; longitude: number } | null
  urbanAssetCounts: UrbanAssetCategoryCounts
  urbanAssetTotal: number
  observations: PreAiObservation[]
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

function buildingMetrics(observations: PreAiObservation[]) {
  const buildings = observations.filter((item) => item.category === 'building')
  return [
    ['Buildings', buildings.length],
    ['Commercial', buildings.filter((item) => item.attributes.building_usage === 'commercial').length],
    ['Residential', buildings.filter((item) => item.attributes.building_usage === 'residential').length],
    ['Matched', buildings.filter((item) => item.attributes.match_status === 'matched').length],
    ['Unmatched', buildings.filter((item) => item.attributes.match_status === 'unmatched').length],
    ['Review Needed', buildings.filter((item) => item.review_status === 'needs_review').length],
  ] as Array<[string, number]>
}

function urbanMetrics(snapshot: ReportSnapshot): Array<[string, number]> {
  return [
    ['Detected Assets', snapshot.urbanAssetTotal],
    ['Road Signs', snapshot.urbanAssetCounts.road_sign],
    ['Electric Poles', snapshot.urbanAssetCounts.electric_pole],
    ['Street Lights', snapshot.urbanAssetCounts.street_light],
    ['Dustbins', snapshot.urbanAssetCounts.dustbin],
    ['Street & Name Board', snapshot.urbanAssetCounts.street_board],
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
      addSectionHeading(SECTION_TITLES[section], 'Saved observations currently visible in the Urban Asset dashboard.')
      addMetricGrid(metrics)
      addBarSummary('Assets by type', metrics.slice(1))
      if (snapshot.urbanAssetTotal === 0) {
        addEmptyNotice('No saved urban asset observations are available for the current scope.')
      }
    }
    if (section === 'building') {
      const metrics = buildingMetrics(snapshot.observations)
      addSectionHeading(SECTION_TITLES[section], 'Building characteristics and property comparison dashboard.')
      addMetricGrid(metrics)
      addBarSummary('Buildings by current dashboard classification', metrics.slice(1, 5))
      if (metrics[0][1] === 0) {
        addEmptyNotice('No building or property analysis data is available in the current dashboard.')
      }
    }
    if (section === 'satellite') {
      addSectionHeading(SECTION_TITLES[section], 'Satellite-based land and infrastructure dashboard.')
      addMetricGrid([
        ['Solar Observations', 'Not available'],
        ['Parking Areas', 'Not available'],
        ['Buildings / Rooftops', 'Not available'],
        ['Open-Space Observations', 'Not available'],
      ])
      addEmptyNotice('No satellite imagery source or analytical processing is connected yet.')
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
