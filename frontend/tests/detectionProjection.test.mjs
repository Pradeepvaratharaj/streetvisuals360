import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/services/detectionProjection.ts', import.meta.url), 'utf8')
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText
const { projectDetection, detectionView, detectionFocusPov } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`)
const view = { panoramaId: 'saved', heading: 0, pitch: 0, fov: 90, width: 640, height: 640, box: [160,160,480,480] }
test('original viewpoint reproduces the source box, including pitched and wrapped headings', () => {
  for (const heading of [0,359,720]) for (const pitch of [-45,0,45]) {
    const points = projectDetection({...view,heading,pitch},heading,pitch,1,640,640)
    points.forEach((p,i)=>p.forEach((v,j)=>assert.ok(Math.abs(v-[[160,160],[480,160],[480,480],[160,480]][i][j])<1e-8)))
  }
})
test('turning away hides the detection',()=>assert.equal(projectDetection(view,180,0,1,640,640).length,0))
test('resize preserves relative position',()=>assert.ok(Math.abs(projectDetection(view,0,0,1,320,320)[0][0]-80)<1e-8))
test('edge clipping stays inside the viewport',()=>{
  const points=projectDetection(view,45,0,1,600,240)
  assert.ok(points.length>=3)
  points.forEach(([x,y])=>assert.ok(x>=-1e-8 && x<=600+1e-8 && y>=-1e-8 && y<=240+1e-8))
})
test('zoom increases detection size',()=>{
  const points=projectDetection(view,0,0,2,640,640)
  assert.ok(Math.min(...points.map(p=>p[0]))<160)
})
test('missing or malformed provenance does not invent a box',()=>{
  assert.equal(detectionView(null),null)
  assert.equal(detectionView({panorama:{bounding_region:{coordinate_space:'image',pixels:{x1:0,y1:0,x2:10,y2:10}}}}),null)
})
test('stored YOLO evidence is reusable without an image',()=>{
  const detail={asset_type:'street_light',confidence:0.92,panorama:{panorama_id:'saved',heading:0,pitch:0,field_of_view:90,
    bounding_region:{coordinate_space:'image',image_width:640,image_height:640,pixels:{x1:160,y1:160,x2:480,y2:480}}}}
  assert.equal(detectionView(detail).label,'street light · 92%')
  assert.deepEqual(detectionView(detail).box,view.box)
})
test('stored building evidence receives a stable sighting label',()=>{
  const detail={observation_id:11580,building_use:'commercial',confidence:0.9,panorama:{panorama_id:'saved',heading:0,pitch:0,field_of_view:90,
    bounding_region:{coordinate_space:'image',image_width:640,image_height:640,pixels:{x1:10,y1:20,x2:300,y2:400}}}}
  assert.equal(detectionView(detail).label,'B-11580 · commercial · 90%')
})
test('detection focus turns from the source heading to each box center',()=>{
  const centered=detectionFocusPov(view)
  assert.ok(Math.abs(centered.heading)<1e-8)
  assert.ok(Math.abs(centered.pitch)<1e-8)
  const left=detectionFocusPov({...view,heading:251,box:[0,80,164,358]})
  const right=detectionFocusPov({...view,heading:251,box:[362,236,512,358],width:512,height:512})
  assert.ok(left.heading<251)
  assert.ok(right.heading>251)
  assert.ok(right.heading-left.heading>50)
})
