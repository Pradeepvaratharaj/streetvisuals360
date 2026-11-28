import { useEffect } from 'react'
import Brand from './Brand'
import SearchPanel from './SearchPanel'
import logo from '../assets/street-visuals-360-logo.png'

type LandingPageProps = {
  onLaunch: () => void
}

const features = [
  {
    number: '01',
    preview: 'building',
    title: 'Building Intelligence',
    description:
      'Future AI-assisted classification of residential and commercial buildings, visible floors, condition, and observable property characteristics.',
  },
  {
    number: '02',
    preview: 'assets',
    title: 'Urban Asset Identification',
    description:
      'Planned detection of electricity poles, transformers, streetlights, dustbins, street signs, and other visible infrastructure.',
  },
  {
    number: '03',
    preview: 'ocr',
    title: 'OCR-Assisted Identification',
    description:
      'Planned extraction of visible building names, business signboards, and other readable street-level text where available.',
  },
  {
    number: '04',
    preview: null,
    title: 'Record Comparison',
    description:
      'Compare AI-derived observations with available official or reference records using matched, unmatched, and discrepancy review concepts.',
  },
  {
    number: '05',
    preview: 'urban',
    title: 'Street-Level Intelligence',
    description:
      'Organize building and infrastructure observations in their street-level geographic context for focused investigation.',
  },
  {
    number: '06',
    preview: null,
    title: 'Dashboard & Analytics',
    description:
      'Future street-wise summaries for building counts, asset counts, discrepancies, and observations that require human review.',
  },
]

type FeaturePreviewKind = 'building' | 'assets' | 'ocr' | 'urban'

const previewTiles: Record<Exclude<FeaturePreviewKind, 'ocr'>, string[]> = {
  building: ['Residential', 'Commercial', 'Residential + Commercial', 'Visible Floors', 'AC Unit', 'Educational', 'Government', 'Religious', 'Industrial', 'Visible OCR'],
  assets: ['Road Signs', 'Electric Pole', 'Street Light', 'Transformer', 'Dustbin', 'Street & Name Board'],
  urban: ['Road Features', 'Road Condition', 'Trees', 'Accessibility', 'Infrastructure Condition', 'Infrastructure Gap', 'Maintenance', 'Field Verification'],
}

function PreviewGlyph({ label }: { label: string }) {
  const normalized = label.toLowerCase()
  if (normalized.includes('commercial')) {
    return <svg viewBox="0 0 32 32" aria-hidden="true"><path d="M5 13h22v14H5zM4 13l3-7h18l3 7M4 13c1 4 5 4 6 0 1 4 5 4 6 0 1 4 5 4 6 0 1 4 5 4 6 0M9 19h8v8" /></svg>
  }
  if (normalized.includes('building') || normalized.includes('residential') || normalized.includes('government') || normalized.includes('religious') || normalized.includes('educational')) {
    return <svg viewBox="0 0 32 32" aria-hidden="true"><path d="M5 27V12l11-7 11 7v15M10 15h5v5h-5zM19 15h5v5h-5zM13 27v-5h6v5" /></svg>
  }
  if (normalized.includes('pole') || normalized.includes('light')) {
    return <svg viewBox="0 0 32 32" aria-hidden="true"><path d="M16 5v23M8 10h16M11 14l5-4 5 4M11 28h10" /></svg>
  }
  if (normalized.includes('tree')) {
    return <svg viewBox="0 0 32 32" aria-hidden="true"><path d="M16 27v-7M11 27h10M16 5c-5 0-7 4-6 8-4 2-3 8 2 9 2 1 3 0 4-1 2 2 6 1 7-2 2-3 0-6-2-7 1-4-1-7-5-7z" /></svg>
  }
  if (normalized.includes('floor')) {
    return <svg viewBox="0 0 32 32" aria-hidden="true"><path d="M8 27V5h16v22M8 12h16M8 20h16M12 8h3M18 8h3M12 16h3M18 16h3" /></svg>
  }
  return <svg viewBox="0 0 32 32" aria-hidden="true"><path d="M7 26V14l7 4v-7l7 5V7h5v19zM11 22h3M17 22h3M23 22h2" /></svg>
}

function FeaturePreview({ kind }: { kind: FeaturePreviewKind }) {
  if (kind === 'ocr') {
    return (
      <div className="feature-card__preview feature-card__preview--ocr" aria-label="OCR-assisted building observation preview">
        <div className="preview-observation__heading">
          <span><b>MX</b><strong>B-21417<br /><em>Mixed Use</em></strong></span>
          <small>95% confidence</small>
        </div>
        <p>2 visible floors · shopfront</p>
        <p>Street View evidence · heading 0°</p>
        <strong>Open saved detection position in Street View →</strong>
        <footer>Visible sign: Ammi Ice Cream, Swetha Fancy, Apparels</footer>
      </div>
    )
  }
  return (
    <div className={`feature-card__preview feature-card__preview--${kind}`} aria-label={`${kind} capability preview`}>
      {previewTiles[kind].map((label) => (
        <span className="feature-preview-tile" key={label}>
          <PreviewGlyph label={label} />
          <small>{label}</small>
        </span>
      ))}
    </div>
  )
}

const useCases = [
  'Property and building intelligence',
  'Potentially unmatched commercial buildings for verification',
  'Urban asset monitoring',
  'Street-level infrastructure intelligence',
  'Evidence-led human verification',
]

function LandingPage({ onLaunch }: LandingPageProps) {
  useEffect(() => {
    const targetId = window.location.hash
    if (!['#home', '#features', '#about'].includes(targetId)) return

    let restoreFrame = 0
    const frame = window.requestAnimationFrame(() => {
      const target = document.querySelector(targetId)
      if (!target) return
      const previousBehavior = document.documentElement.style.scrollBehavior
      document.documentElement.style.scrollBehavior = 'auto'
      target.scrollIntoView()
      restoreFrame = window.requestAnimationFrame(() => {
        document.documentElement.style.scrollBehavior = previousBehavior
      })
    })
    return () => {
      window.cancelAnimationFrame(frame)
      window.cancelAnimationFrame(restoreFrame)
    }
  }, [])

  return (
    <div className="landing-page">
      <header className="site-header">
        <a className="brand-link" href="#home" aria-label="Street Visuals 360 home">
          <Brand compact />
        </a>
        <nav aria-label="Main navigation">
          <a href="#home">Home</a>
          <a href="#features">Features</a>
          <a href="#about">About</a>
        </nav>
        <button className="button button--small" onClick={onLaunch} type="button">
          Launch<span className="button-label-wide"> Platform</span>
          <span aria-hidden="true">↗</span>
        </button>
      </header>

      <main>
        <section className="page-section hero-section" id="home">
          <div className="hero-grid section-shell">
            <div className="hero-copy">
              <div className="eyebrow"><span /> Street-level geospatial intelligence</div>
              <h1>See the street.<br /><em>Understand the city.</em></h1>
              <p className="hero-lede">
                Street Visuals 360 brings together approved Google Street View context,
                Computer Vision, GeoAI, and GIS to support evidence-led understanding of
                properties and public infrastructure.
              </p>
              <div className="hero-actions">
                <button className="button button--primary" onClick={onLaunch} type="button">
                  Launch Street Visuals 360 <span aria-hidden="true">→</span>
                </button>
                <a className="text-link" href="#features">Explore capabilities ↓</a>
              </div>
            </div>

            <div className="hero-visual" aria-label="Street Visuals 360 concept preview">
              <div className="coordinate-label">13.08° N / 80.27° E</div>
              <div className="visual-orbit visual-orbit--outer" />
              <div className="visual-orbit visual-orbit--inner" />
              <div className="logo-stage">
                <img src={logo} alt="Street Visuals 360" />
              </div>
              <div className="visual-callout visual-callout--top">
                <span className="status-dot" /> Geographic context
              </div>
              <div className="visual-callout visual-callout--bottom">
                <strong>360°</strong> street perspective
              </div>
            </div>

            <div className="hero-search">
              <div className="hero-search__heading">
                <div>
                  <span className="section-kicker">Parcel discovery</span>
                  <h2>Find a property reference</h2>
                </div>
                <span className="demo-pill">Interface preview</span>
              </div>
              <SearchPanel />
            </div>
          </div>
        </section>

        <section className="page-section features-section" id="features">
          <div className="section-shell">
            <div className="section-heading">
              <div>
                <span className="section-kicker">Platform capabilities</span>
                <h2>Intelligence designed for the street.</h2>
              </div>
              <p>
                A planned set of visual and geospatial tools for turning street-level
                observations into structured, reviewable intelligence.
              </p>
            </div>
            <div className="feature-grid">
              {features.map((feature) => (
                <article className="feature-card" key={feature.number}>
                  <div className="feature-card__top">
                    <span className="feature-number">{feature.number}</span>
                    <span className="feature-arrow" aria-hidden="true">↗</span>
                  </div>
                  {feature.preview
                    ? <FeaturePreview kind={feature.preview as FeaturePreviewKind} />
                    : <div className="feature-card__preview-slot" aria-hidden="true" />}
                  <h3>{feature.title}</h3>
                  <p>{feature.description}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section className="page-section about-section" id="about">
          <div className="section-shell">
            <div className="about-workflow-layout">
              <figure className="workflow-visual">
                <div className="workflow-visual__grid" aria-hidden="true">
                  <span className="workflow-visual__road" />
                  <span className="workflow-visual__pin">01</span>
                  <span className="workflow-visual__pin workflow-visual__pin--two">02</span>
                  <img src={logo} alt="" />
                </div>
                <figcaption>
                  <strong>Street context becomes geographic evidence.</strong>
                  <span>Official boundary · OSM roads · permitted Street View</span>
                </figcaption>
              </figure>
            </div>

            <div className="about-use-cases">
              <div className="use-cases">
                <span className="section-kicker">Use cases</span>
                <ul>
                  {useCases.map((useCase) => (
                    <li key={useCase}><span aria-hidden="true">✓</span>{useCase}</li>
                  ))}
                </ul>
              </div>
            </div>

            <footer className="site-footer">
              <p className="site-footer__quote">“See the street.<br />Understand the city.”</p>
              <div className="site-footer__logo">
                <img src={logo} alt="Street Visuals 360" />
              </div>
              <button className="button button--primary" onClick={onLaunch} type="button">
                Launch Preview <span aria-hidden="true">→</span>
              </button>
            </footer>
          </div>
        </section>
      </main>
    </div>
  )
}

export default LandingPage
