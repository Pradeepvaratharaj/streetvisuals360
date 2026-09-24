import { importLibrary, setOptions } from '@googlemaps/js-api-loader'
import type { LocationAddress } from './api'

let configured = false

function configureGoogleMaps(): void {
  if (configured) return

  const apiKey = import.meta.env.VITE_GOOGLE_MAPS_API_KEY?.trim()
  if (!apiKey) {
    throw new Error('VITE_GOOGLE_MAPS_API_KEY is not configured')
  }

  setOptions({
    key: apiKey,
    v: 'weekly',
    authReferrerPolicy: 'origin',
  })
  configured = true
}

export async function loadGoogleMapLibraries(): Promise<{
  maps: google.maps.MapsLibrary
  streetView: google.maps.StreetViewLibrary
}> {
  configureGoogleMaps()
  const [maps, streetView] = await Promise.all([
    importLibrary('maps'),
    importLibrary('streetView'),
  ])
  return { maps, streetView }
}

function addressPart(
  results: google.maps.GeocoderResult[],
  types: string[],
): string | null {
  for (const type of types) {
    for (const result of results) {
      const component = result.address_components.find((candidate) => (
        candidate.types.includes(type)
      ))
      if (component) return component.long_name
    }
  }
  return null
}

export async function reverseGeocodeLocation(
  location: { lat: number; lng: number },
  fallbackStreetName: string,
): Promise<LocationAddress> {
  configureGoogleMaps()
  const { Geocoder } = await importLibrary('geocoding') as google.maps.GeocodingLibrary
  const response = await new Geocoder().geocode({ location })
  const results = response.results
  const result = results[0]
  if (!result) {
    return {
      street_name: fallbackStreetName,
      locality: null,
      taluk: null,
      district: null,
      formatted_address: null,
    }
  }
  const providerStreetName = addressPart(results, ['route'])
  const usableFallbackStreetName = fallbackStreetName !== 'Unnamed road'
    ? fallbackStreetName
    : null
  return {
    street_name: providerStreetName || usableFallbackStreetName || 'Unnamed road',
    locality: addressPart(results, [
      'sublocality_level_1', 'sublocality_level_2', 'sublocality',
      'neighborhood', 'locality', 'postal_town', 'administrative_area_level_4',
    ]),
    taluk: addressPart(results, ['administrative_area_level_3']),
    district: addressPart(results, ['administrative_area_level_2']),
    formatted_address: result.formatted_address || null,
  }
}
