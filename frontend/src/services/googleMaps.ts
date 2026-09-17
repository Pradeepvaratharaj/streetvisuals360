import { importLibrary, setOptions } from '@googlemaps/js-api-loader'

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
