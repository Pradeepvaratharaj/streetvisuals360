const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'

export type StudyAreaProperties = {
  townname: string
  ward_lgd_name: string
  state: string
  zone: string
  data_source: 'FARMWISEAI_PROVIDED'
}

export type StudyAreaCollection = {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    id?: number
    geometry: {
      type: 'MultiPolygon'
      coordinates: number[][][][]
    }
    properties: StudyAreaProperties
  }>
}

function isStudyAreaCollection(value: unknown): value is StudyAreaCollection {
  if (!value || typeof value !== 'object') return false

  const collection = value as Partial<StudyAreaCollection>
  return (
    collection.type === 'FeatureCollection' &&
    Array.isArray(collection.features) &&
    collection.features.every(
      (feature) =>
        feature.type === 'Feature' &&
        feature.geometry?.type === 'MultiPolygon' &&
        Array.isArray(feature.geometry.coordinates) &&
        feature.properties?.data_source === 'FARMWISEAI_PROVIDED',
    )
  )
}

export async function fetchStudyArea(signal: AbortSignal): Promise<StudyAreaCollection> {
  const response = await fetch(`${API_BASE_URL}/study-area`, {
    headers: { Accept: 'application/geo+json, application/json' },
    signal,
  })

  if (!response.ok) {
    throw new Error('Study-area request failed')
  }

  const data: unknown = await response.json()
  if (!isStudyAreaCollection(data)) {
    throw new Error('Study-area response is not valid GeoJSON')
  }

  return data
}
