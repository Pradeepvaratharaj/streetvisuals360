export type ScaledSolarEstimates = {
  bimonthlyGenerationUnits: number | null
  bimonthlyBillOffsetMinInr: number | null
  bimonthlyBillOffsetMaxInr: number | null
}

export function calculateScaledSolarEstimates(
  enteredCapacityKw: number | null,
  maximumCapacityKw: number,
  maximumBimonthlyGenerationUnits: number | null,
  maximumBimonthlyBillOffsetMinInr: number | null,
  maximumBimonthlyBillOffsetMaxInr: number | null,
): ScaledSolarEstimates {
  const ratio = enteredCapacityKw == null ? 1 : enteredCapacityKw / maximumCapacityKw
  return {
    bimonthlyGenerationUnits: maximumBimonthlyGenerationUnits == null
      ? null
      : maximumBimonthlyGenerationUnits * ratio,
    bimonthlyBillOffsetMinInr: maximumBimonthlyBillOffsetMinInr == null
      ? null
      : maximumBimonthlyBillOffsetMinInr * ratio,
    bimonthlyBillOffsetMaxInr: maximumBimonthlyBillOffsetMaxInr == null
      ? null
      : maximumBimonthlyBillOffsetMaxInr * ratio,
  }
}

export function createManualSolarCapacityRow(
  maximumCapacityKw: number,
  onCapacityChange?: (enteredCapacityKw: number | null) => void,
): HTMLDivElement {
  const row = document.createElement('div')
  row.className = 'solar-potential-manual-capacity'

  const term = document.createElement('dt')
  term.textContent = 'Manual Capacity (kW)'

  const description = document.createElement('dd')
  const input = document.createElement('input')
  input.type = 'number'
  input.inputMode = 'decimal'
  input.min = '0'
  input.max = String(maximumCapacityKw)
  input.step = 'any'
  input.placeholder = `Below ${maximumCapacityKw.toLocaleString()} kW`
  input.setAttribute('aria-label', `Manual capacity below ${maximumCapacityKw.toLocaleString()} kilowatts`)

  const message = document.createElement('small')
  message.textContent = `Enter a value below ${maximumCapacityKw.toLocaleString()} kW.`

  input.addEventListener('input', () => {
    const enteredCapacity = Number(input.value)
    const error = input.value === ''
      ? ''
      : !Number.isFinite(enteredCapacity) || enteredCapacity <= 0
        ? 'Enter a capacity greater than 0 kW.'
        : enteredCapacity >= maximumCapacityKw
          ? `Capacity must be below ${maximumCapacityKw.toLocaleString()} kW.`
          : ''
    input.setCustomValidity(error)
    input.setAttribute('aria-invalid', error ? 'true' : 'false')
    message.textContent = error || `Enter a value below ${maximumCapacityKw.toLocaleString()} kW.`
    message.classList.toggle('is-error', Boolean(error))
    if (input.value === '') onCapacityChange?.(null)
    else if (!error) onCapacityChange?.(enteredCapacity)
  })

  description.append(input, message)
  row.append(term, description)
  return row
}
