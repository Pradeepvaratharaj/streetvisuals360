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
    title: 'Building Intelligence',
    description:
      'Future AI-assisted classification of residential and commercial buildings, visible floors, condition, and observable property characteristics.',
  },
  {
    number: '02',
    title: 'Urban Asset Identification',
    description:
      'Planned detection of electricity poles, transformers, streetlights, dustbins, street signs, and other visible infrastructure.',
  },
  {
    number: '03',
    title: 'OCR-Assisted Identification',
    description:
      'Planned extraction of visible building names, business signboards, and other readable street-level text where available.',
  },
  {
    number: '04',
    title: 'Record Comparison',
    description:
      'Compare AI-derived observations with available official or reference records using matched, unmatched, and discrepancy review concepts.',
  },
  {
    number: '05',
    title: 'Street-Level Intelligence',
    description:
      'Organize building and infrastructure observations in their street-level geographic context for focused investigation.',
  },
  {
    number: '06',
    title: 'Dashboard & Analytics',
    description:
      'Future street-wise summaries for building counts, asset counts, discrepancies, and observations that require human review.',
  },
]

const workflow = [
  {
    title: 'Discover & Select',
    detail: 'Choose an area, road, location, or supported property reference.',
  },
  {
    title: 'Map Geographic Context',
    detail: 'Connect the official study area with Google Maps and OSM/PostGIS roads.',
  },
  {
    title: 'Access Street View',
    detail: 'Check availability and open permitted interactive street-level context.',
  },
  {
    title: 'Analyze On Demand',
    detail: 'Planned vision and OCR workflows will create clearly labeled observations.',
  },
  {
    title: 'Compare References',
    detail: 'Relate observations to available parcel or reference records without assumptions.',
  },
  {
    title: 'Review Intelligence',
    detail: 'Explore map results, evidence, match status, and items requiring human review.',
  },
]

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
                  <h3>{feature.title}</h3>
                  <p>{feature.description}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section className="page-section about-section" id="about">
          <div className="section-shell">
            <div className="about-intro">
              <span className="section-kicker">How it works</span>
              <h2>From visible streets to verifiable geographic context.</h2>
              <p>
                Street Visuals 360 is being designed to connect permitted street-level
                visual context with geospatial and reference information, helping teams
                investigate what is visible, where it is located, and what needs review.
              </p>
            </div>

            <div className="about-workflow-layout">
              <div className="workflow" aria-label="Street Visuals 360 workflow">
                {workflow.map((step, index) => (
                  <div className="workflow-step" key={step.title}>
                    <span>{String(index + 1).padStart(2, '0')}</span>
                    <div>
                      <strong>{step.title}</strong>
                      <small>{step.detail}</small>
                    </div>
                    {index < workflow.length - 1 && <b aria-hidden="true">→</b>}
                  </div>
                ))}
              </div>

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
