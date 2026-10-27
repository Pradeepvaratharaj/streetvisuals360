import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(
  new URL('../src/utils/buildingSightings.ts', import.meta.url),
  'utf8',
)
const js = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.ESNext,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText
const {
  buildingPanoramaKey,
  buildingFloorMarkerColor,
  buildingPanoramaFloorCount,
  buildingUseForDisplay,
  buildingReviewGroup,
  deduplicateBuildingSightings,
  filterBuildingObservations,
  matchesBuildingCharacteristic,
  matchesBuildingUseFilter,
  scopeBuildingObservationsToStreet,
} = await import(
  `data:text/javascript;base64,${Buffer.from(js).toString('base64')}`
)

function sighting(id, heading, box, overrides = {}) {
  return {
    observation_id: id,
    building_use: 'unknown',
    confidence: 0.9,
    commercial_activity: 'none',
    frontage_type: 'not_visible',
    attributes: {},
    panorama: {
      panorama_id: 'pano-1',
      heading,
      field_of_view: 90,
      bounding_region: {
        image_width: 640,
        image_height: 640,
        pixels: box,
      },
    },
    ...overrides,
  }
}

test('groups the same facade split across adjacent cardinal views', () => {
  const observations = [
    sighting(1, 0, { x1: 185.6, y1: 0, x2: 640, y2: 384 }, {
      building_use: 'residential', confidence: 0.95,
    }),
    sighting(2, 90, { x1: 0, y1: 0, x2: 135.68, y2: 417.28 }, {
      building_use: 'residential', confidence: 0.95,
    }),
  ]
  assert.deepEqual(
    deduplicateBuildingSightings(observations).map((item) => item.observation_id),
    [1],
  )
})

test('groups vertically stacked boxes but preserves adjacent facades', () => {
  const observations = [
    sighting(10, 180, { x1: 21.12, y1: 300.16, x2: 205.44, y2: 471.68 }),
    sighting(11, 180, { x1: 205.44, y1: 300.16, x2: 640, y2: 495.36 }),
    sighting(12, 180, { x1: 286.72, y1: 133.76, x2: 640, y2: 300.16 }),
    sighting(13, 180, { x1: 453.76, y1: 44.16, x2: 640, y2: 134.4 }),
  ]
  assert.deepEqual(
    deduplicateBuildingSightings(observations).map((item) => item.observation_id),
    [10, 11],
  )
})

test('never groups sightings from different panoramas', () => {
  const first = sighting(20, 0, { x1: 0, y1: 0, x2: 640, y2: 640 })
  const second = {
    ...sighting(21, 0, { x1: 0, y1: 0, x2: 640, y2: 640 }),
    panorama: {
      ...sighting(21, 0, { x1: 0, y1: 0, x2: 640, y2: 640 }).panorama,
      panorama_id: 'pano-2',
    },
  }
  assert.equal(deduplicateBuildingSightings([first, second]).length, 2)
})

test('uses a shared key for sightings from the same panorama', () => {
  const first = sighting(30, 0, { x1: 0, y1: 0, x2: 200, y2: 200 })
  const second = sighting(31, 90, { x1: 0, y1: 0, x2: 200, y2: 200 })
  assert.equal(buildingPanoramaKey(first), buildingPanoramaKey(second))
  assert.equal(
    buildingPanoramaKey(first),
    'panorama:pano-1',
  )
})

test('keeps observations without panorama IDs individually selectable', () => {
  const first = sighting(40, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, { panorama: null })
  const second = sighting(41, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, { panorama: null })
  assert.notEqual(buildingPanoramaKey(first), buildingPanoramaKey(second))
})

test('separates residential homes from mixed residential and shopfront buildings', () => {
  const home = sighting(50, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'residential',
  })
  const homeWithShop = sighting(51, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'residential',
    commercial_activity: 'shopfront',
    frontage_type: 'ground_floor_shop',
    attributes: { signage_text: 'Corner Store' },
  })
  const classifiedMixed = sighting(52, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'mixed_use',
  })

  assert.equal(matchesBuildingUseFilter(home, 'residential'), true)
  assert.equal(matchesBuildingUseFilter(homeWithShop, 'residential'), false)
  assert.equal(matchesBuildingUseFilter(homeWithShop, 'mixed_use'), true)
  assert.equal(buildingUseForDisplay(homeWithShop), 'mixed_use')
  assert.equal(matchesBuildingUseFilter(classifiedMixed, 'mixed_use'), true)
})

test('commercial filter requires a commercial-use shopfront or board evidence', () => {
  const shop = sighting(60, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'commercial',
    commercial_activity: 'shopfront',
  })
  const signedBusiness = sighting(61, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'commercial',
    attributes: { signage_text: 'ABC' },
  })
  const genericCommercialBuilding = sighting(62, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'commercial',
  })
  const mixedShop = sighting(63, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'mixed_use',
    commercial_activity: 'shopfront',
  })

  assert.equal(matchesBuildingUseFilter(shop, 'commercial'), true)
  assert.equal(matchesBuildingUseFilter(signedBusiness, 'commercial'), true)
  assert.equal(matchesBuildingUseFilter(genericCommercialBuilding, 'commercial'), false)
  assert.equal(matchesBuildingUseFilter(mixedShop, 'commercial'), false)
})

test('assigns each sighting to one actionable review group', () => {
  const cases = [
    [sighting(64, 0, {}, { building_use: 'residential' }), 'residential', 'group-residential'],
    [sighting(65, 0, {}, {
      building_use: 'residential',
      frontage_type: 'ground_floor_shop',
    }), 'mixed_use', 'group-mixed-use'],
    [sighting(66, 0, {}, {
      building_use: 'commercial',
      commercial_activity: 'shopfront',
    }), 'commercial', 'group-commercial'],
    [sighting(67, 0, {}, { building_use: 'educational' }), 'public_services', 'group-public'],
    [sighting(68, 0, {}, { building_use: 'industrial' }), 'industrial', 'group-industrial'],
    [sighting(69, 0, {}, { building_use: 'unknown' }), 'unclassified', 'group-unclassified'],
    [sighting(70, 0, {}, { building_use: 'commercial' }), 'unclassified', 'group-unclassified'],
  ]

  for (const [observation, expectedGroup, characteristic] of cases) {
    assert.equal(buildingReviewGroup(observation), expectedGroup)
    assert.equal(matchesBuildingCharacteristic(observation, characteristic), true)
  }
})

test('filters street map observations by the selected building group', () => {
  const home = sighting(72, 0, {}, { building_use: 'residential' })
  const shop = sighting(73, 0, {}, {
    building_use: 'commercial',
    commercial_activity: 'shopfront',
  })
  const streetObservations = [home, shop]

  assert.deepEqual(filterBuildingObservations(streetObservations, 'group-residential'), [home])
  assert.deepEqual(filterBuildingObservations(streetObservations, 'group-commercial'), [shop])
  assert.deepEqual(filterBuildingObservations(streetObservations, ''), streetObservations)
  assert.deepEqual(filterBuildingObservations([], 'group-residential'), [])
})

test('map characteristic filters match the result-card categories', () => {
  const home = sighting(70, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'residential',
    visible_floors: 2,
  })
  const shop = sighting(71, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    building_use: 'commercial',
    commercial_activity: 'shopfront',
    attributes: { signage_text: 'Bakery' },
  })
  const buildingWithAirConditioner = sighting(
    72,
    0,
    { x1: 0, y1: 0, x2: 200, y2: 200 },
    { attributes: { air_conditioners: [{ confidence: 0.9 }] } },
  )

  assert.equal(matchesBuildingCharacteristic(home, 'building-usage'), true)
  assert.equal(matchesBuildingCharacteristic(home, 'floors'), true)
  assert.equal(matchesBuildingCharacteristic(home, 'commercial'), false)
  assert.equal(matchesBuildingCharacteristic(shop, 'building-usage'), false)
  assert.equal(matchesBuildingCharacteristic(shop, 'commercial'), true)
  assert.equal(
    matchesBuildingCharacteristic(buildingWithAirConditioner, 'air-conditioner'),
    true,
  )
  assert.equal(matchesBuildingCharacteristic(home, 'air-conditioner'), false)
})

test('maps visible floor counts to the requested marker colors', () => {
  assert.equal(buildingFloorMarkerColor(1), '#2563eb')
  assert.equal(buildingFloorMarkerColor(2), '#eab308')
  assert.equal(buildingFloorMarkerColor(3), '#16a34a')
  assert.equal(buildingFloorMarkerColor(4), '#dc2626')
  assert.equal(buildingFloorMarkerColor(0), null)
  assert.equal(buildingFloorMarkerColor(null), null)
})

test('scopes merged area and street sightings to the selected street', () => {
  const selectedStreetObservation = sighting(90, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    street_id: 'street-a',
  })
  const otherStreetObservation = sighting(91, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
    street_id: 'street-b',
  })
  const observations = [selectedStreetObservation, otherStreetObservation]

  assert.deepEqual(
    scopeBuildingObservationsToStreet(observations, 'street-a'),
    [selectedStreetObservation],
  )
  assert.deepEqual(scopeBuildingObservationsToStreet(observations, null), observations)
})

test('keeps a panorama floor color stable when a different sighting is selected', () => {
  const observations = [
    sighting(80, 0, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
      visible_floors: 5,
      floor_confidence: 0.94,
      confidence: 0.95,
    }),
    sighting(81, 90, { x1: 0, y1: 0, x2: 200, y2: 200 }, {
      visible_floors: 3,
      floor_confidence: 0.71,
      confidence: 0.9,
    }),
  ]
  const floorCountBeforeSelection = buildingPanoramaFloorCount(observations)
  const floorColorBeforeSelection = buildingFloorMarkerColor(floorCountBeforeSelection)
  const clickedObservation = observations[1]
  const floorCountAfterSelection = buildingPanoramaFloorCount(observations)

  assert.equal(clickedObservation.visible_floors, 3)
  assert.equal(floorCountBeforeSelection, 5)
  assert.equal(floorCountAfterSelection, floorCountBeforeSelection)
  assert.equal(buildingFloorMarkerColor(floorCountAfterSelection), '#dc2626')
})
