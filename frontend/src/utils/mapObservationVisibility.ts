export type IntelligenceMapModule = 'urban' | 'property' | 'satellite'
export type StudyAreaMapProvider = 'google' | 'maplibre'
export type SatelliteAnalysis = '' | 'solar' | 'solar-detection' | 'rooftop' | 'open-space'

export function mapProviderForModule(
  module: IntelligenceMapModule,
  preferredProvider: StudyAreaMapProvider,
): StudyAreaMapProvider {
  return module === 'satellite' ? 'google' : preferredProvider
}

export function googleMapTypeForModule(
  module: IntelligenceMapModule,
): 'roadmap' | 'satellite' {
  return module === 'satellite' ? 'satellite' : 'roadmap'
}

export function roadOverlaysVisibleForModule(
  module: IntelligenceMapModule,
): boolean {
  return module !== 'satellite'
}

export function shouldShowUrbanInventory(
  module: IntelligenceMapModule,
  hasSelectedAssetCategory: boolean,
  hasUrbanQueryResults: boolean,
  hasLoadedInventory = false,
) {
  return module === 'urban'
    && (hasSelectedAssetCategory || hasUrbanQueryResults || hasLoadedInventory)
}

export function observationIsVisibleForModule(
  module: IntelligenceMapModule,
  category: 'asset' | 'building',
) {
  if (module === 'urban') return category === 'asset'
  if (module === 'property') return category === 'building'
  return false
}
