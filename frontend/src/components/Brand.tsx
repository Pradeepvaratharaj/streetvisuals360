import logo from '../assets/street-visuals-360-logo.png'

type BrandProps = {
  compact?: boolean
}

function Brand({ compact = false }: BrandProps) {
  return (
    <span className={`brand ${compact ? 'brand--compact' : ''}`}>
      <span className="brand__mark">
        <img src={logo} alt="" />
      </span>
      <span className="brand__name">
        Street Visuals <strong>360</strong>
      </span>
    </span>
  )
}

export default Brand
