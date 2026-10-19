export type IntelligenceMapModule = 'urban' | 'property' | 'satellite'

export function shouldShowUrbanInventory(
  module: IntelligenceMapModule,
  hasSelectedAssetCategory: boolean,
  hasUrbanQueryResults: boolean,
) {
  return module === 'urban' && (hasSelectedAssetCategory || hasUrbanQueryResults)
}

export function observationIsVisibleForModule(
  module: IntelligenceMapModule,
  category: 'asset' | 'building',
) {
  if (module === 'urban') return category === 'asset'
  if (module === 'property') return category === 'building'
  return false
}
