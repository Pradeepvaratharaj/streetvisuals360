const SQUARE_METRES_PER_ACRE = 4046.8564224

export function formatAcres(areaM2: number): string {
  return `${(areaM2 / SQUARE_METRES_PER_ACRE).toFixed(2)} acres`
}

export function formatSquareMetresAndAcres(areaM2: number): string {
  const squareMetres = Math.round(areaM2).toLocaleString()
  return `${squareMetres} m² · ${formatAcres(areaM2)}`
}
