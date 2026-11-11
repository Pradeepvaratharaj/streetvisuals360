import type { UrbanAssetType } from './api'

// Shared, fixed SVG artwork for category cards and saved-detection markers.
export const assetSymbolDrawing: Record<UrbanAssetType, string> = {
  road_sign: '<rect x="18" y="6" width="12" height="27" rx="5"/><circle cx="24" cy="12" r="2.3"/><circle cx="24" cy="19.5" r="2.3"/><circle cx="24" cy="27" r="2.3"/><path d="M24 33v9M18 42h12"/>',
  electric_pole: '<path d="M24 5v38M12 14h24M16 19l8-5 8 5M14 27h20M12 14L6 21M36 14l6 7"/>',
  street_light: '<path d="M14 43h15M21 43V13c0-5 4-8 9-8h7M34 5h7l-2 6h-8zM35 14l-2 4M40 14l2 4"/>',
  transformer: '<rect x="12" y="13" width="24" height="25" rx="3"/><path d="M18 13V8h12v5M18 20h12M18 26h12M19 38v5M29 38v5M8 43h32"/><circle cx="18" cy="32" r="2"/><circle cx="30" cy="32" r="2"/>',
  dustbin: '<path d="M14 14h20l-2 28H16zM11 14h26M19 9h10M20 20v15M28 20v15"/>',
  street_board: '<rect x="8" y="8" width="32" height="20" rx="2"/><path d="M14 15h20M14 21h13M24 28v15M18 43h12"/>',
  tree: '<path d="M24 43V29M17 43h14"/><path d="M24 7c-7 0-11 5-10 11-5 2-6 9-2 13 3 3 8 3 12 0 4 3 9 3 12 0 4-4 3-11-2-13 1-6-3-11-10-11z"/>',
  ac_condenser: '<rect x="8" y="13" width="32" height="24" rx="4"/><circle cx="24" cy="25" r="7"/><path d="M24 18v14M17 25h14M19 20l10 10M29 20L19 30M13 42h22M16 37v5M32 37v5"/>',
  government_building: '<path d="M5 18h38L24 7zM9 22h30M11 39h26M7 43h34"/><path d="M14 22v17M21 22v17M28 22v17M35 22v17"/>',
}

export function assetMarkerUrl(type: UrbanAssetType, selected: boolean, verified: boolean): string {
  const color = verified ? '#7c3aed' : '#0f766e'
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 56 56"><rect x="2" y="2" width="52" height="52" rx="12" fill="${selected ? '#fef3c7' : '#ffffff'}" stroke="${selected ? '#f59e0b' : color}" stroke-width="3"/><g transform="translate(4 4)" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${assetSymbolDrawing[type]}</g></svg>`
  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`
}
