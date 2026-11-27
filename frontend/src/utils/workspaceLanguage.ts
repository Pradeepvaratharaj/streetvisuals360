export type WorkspaceLanguage = 'en' | 'ta'

export const WORKSPACE_LANGUAGE_STORAGE_KEY = 'sv360-workspace-language'

const TAMIL_TRANSLATIONS: Record<string, string> = {
  'LIVE MAP · PROTOTYPE INTELLIGENCE WORKSPACE': 'நேரடி வரைபடம் · மாதிரி நுண்ணறிவுப் பணியகம்',
  'Return to website': 'தளத்திற்குச் செல்',
  'Home': 'முகப்பு',
  'Official study area': 'அதிகாரப்பூர்வ ஆய்வுப் பகுதி',
  'FarmwiseAI-provided study boundary': 'FarmwiseAI வழங்கிய ஆய்வு எல்லை',
  'Loading boundary…': 'எல்லை ஏற்றப்படுகிறது…',
  'Street Visuals 360 Intelligence': 'Street Visuals 360 நுண்ணறிவு',
  'Urban Intelligence': 'நகர்ப்புற நுண்ணறிவு',
  'Street assets and infrastructure analysis': 'தெருச் சொத்துகள் மற்றும் உள்கட்டமைப்பு பகுப்பாய்வு',
  'Building & Property': 'கட்டிடம் மற்றும் சொத்து',
  'Building characteristics and property intelligence': 'கட்டிட அம்சங்கள் மற்றும் சொத்து நுண்ணறிவு',
  'Satellite Intelligence': 'செயற்கைக்கோள் நுண்ணறிவு',
  'Satellite-based land and infrastructure analysis': 'செயற்கைக்கோள் அடிப்படையிலான நிலம் மற்றும் உள்கட்டமைப்பு பகுப்பாய்வு',
  'Urban Analysis': 'நகர்ப்புற பகுப்பாய்வு',
  'Building property analysis': 'கட்டிடம் மற்றும் சொத்து பகுப்பாய்வு',
  'Satellite Analysis': 'செயற்கைக்கோள் பகுப்பாய்வு',
  'Street asset observations': 'தெருச் சொத்து பதிவுகள்',
  'Asset observation register': 'சொத்து கண்காணிப்புப் பதிவேடு',
  'Municipal operations · observation register': 'நகராட்சி செயல்பாடுகள் · கண்காணிப்புப் பதிவேடு',
  'Urban Asset Oversight': 'நகர்ப்புற சொத்து மேற்பார்வை',
  'Building use & visible features': 'கட்டிடப் பயன்பாடு மற்றும் காணக்கூடிய அம்சங்கள்',
  'Building observations': 'கட்டிடக் கண்காணிப்புகள்',
  'Street View': 'தெருக் காட்சி',
  'Interactive Street View': 'ஊடாடும் தெருக் காட்சி',
  'Street View available': 'தெருக் காட்சி கிடைக்கிறது',
  'Street View locations': 'தெருக் காட்சி இடங்கள்',
  'Verified Street View': 'சரிபார்க்கப்பட்ட தெருக் காட்சி',
  'Visible indicators from Street View': 'தெருக் காட்சியில் காணப்படும் குறியீடுகள்',
  'Current Street View location': 'தற்போதைய தெருக் காட்சி இடம்',
  'Google Maps': 'Google வரைபடம்',
  'MapLibre': 'MapLibre',
  'Map': 'வரைபடம்',
  'Layers': 'அடுக்குகள்',
  'Study area': 'ஆய்வுப் பகுதி',
  'Secondary boundary': 'துணை எல்லை',
  'Thiruparankundram': 'திருப்பரங்குன்றம்',
  'Choose boundary to view': 'காண வேண்டிய எல்லையைத் தேர்ந்தெடுக்கவும்',
  'Primary': 'முதன்மை',
  'Secondary': 'துணை',
  'Loading primary boundary…': 'முதன்மை எல்லை ஏற்றப்படுகிறது…',
  'Coimbatore · Ward 29 · Primary': 'Coimbatore · வார்டு 29 · முதன்மை',
  'Thiruparankundram · Custom secondary': 'திருப்பரங்குன்றம் · தனிப்பயன் துணை எல்லை',
  'Custom boundary · Ward 97 + marked extension': 'தனிப்பயன் எல்லை · வார்டு 97 + குறிக்கப்பட்ட விரிவாக்கம்',
  'View Thiruparankundram secondary boundary': 'திருப்பரங்குன்றம் துணை எல்லையைக் காட்டு',
  'Fit the Thiruparankundram Ward 97 secondary boundary in the map': 'வரைபடத்தில் திருப்பரங்குன்றம் வார்டு 97 துணை எல்லையை முழுமையாகக் காட்டு',
  'Street View coverage': 'தெருக் காட்சி பரவல்',
  'Map provider': 'வரைபட வழங்குநர்',
  'Centroid': 'மையப் புள்ளி',
  'Open Buildings': 'Open Buildings',
  'OSM fallback gaps': 'OSM மாற்று இடைவெளிகள்',
  'Keyboard shortcuts': 'விசைப்பலகை குறுக்குவழிகள்',
  'Toggle fullscreen view': 'முழுத்திரைக் காட்சியை மாற்று',
  'Map camera controls': 'வரைபடக் காட்சி கட்டுப்பாடுகள்',
  'Zoom in': 'பெரிதாக்கு',
  'Zoom out': 'சிறிதாக்கு',
  'Terms': 'விதிமுறைகள்',
  'Report a map error': 'வரைபடப் பிழையைத் தெரிவி',
  'Fit boundary': 'எல்லையை முழுமையாகக் காட்டு',
  'Official boundary': 'அதிகாரப்பூர்வ எல்லை',
  'Official study boundary': 'அதிகாரப்பூர்வ ஆய்வு எல்லை',
  'OpenStreetMap basemap': 'OpenStreetMap அடிப்படை வரைபடம்',
  'OSM analytical roads could not be loaded. The official boundary remains available.': 'OSM பகுப்பாய்வுச் சாலைகளை ஏற்ற முடியவில்லை. அதிகாரப்பூர்வ எல்லை தொடர்ந்து கிடைக்கும்.',
  'Fit official study boundary in map': 'வரைபடத்தில் அதிகாரப்பூர்வ ஆய்வு எல்லையை முழுமையாகக் காட்டு',
  'Fit the complete official study boundary in the map': 'வரைபடத்தில் முழு அதிகாரப்பூர்வ ஆய்வு எல்லையையும் காட்டு',
  'Loading Google Maps': 'Google வரைபடம் ஏற்றப்படுகிறது',
  'Loading Google Maps and official study area...': 'Google வரைபடமும் அதிகாரப்பூர்வ ஆய்வுப் பகுதியும் ஏற்றப்படுகின்றன...',
  'Move cursor over map': 'வரைபடத்தின் மீது சுட்டியை நகர்த்தவும்',
  'Selected map context': 'தேர்ந்தெடுக்கப்பட்ட வரைபடச் சூழல்',
  'Current search context': 'தற்போதைய தேடல் சூழல்',
  'Current Analysis Street': 'தற்போதைய பகுப்பாய்வுத் தெரு',
  'Study area and logical streets': 'ஆய்வுப் பகுதி மற்றும் தர்க்கரீதியான தெருக்கள்',
  'Logical Street': 'தர்க்கரீதியான தெரு',
  'Street': 'தெரு',
  'Street ID': 'தெரு அடையாள எண்',
  'Road ID': 'சாலை அடையாள எண்',
  'Road type': 'சாலை வகை',
  'Coordinates': 'ஆயத்தொலைவுகள்',
  'Latitude': 'அட்சரேகை',
  'Longitude': 'தீர்க்கரேகை',
  'Location': 'இடம்',
  'Search': 'தேடு',
  'Ask': 'கேள்',
  'Ask Street Visuals 360': 'Street Visuals 360-இடம் கேளுங்கள்',
  'Search a location or click a road to query its saved urban assets...': 'இடத்தைத் தேடவும் அல்லது சேமிக்கப்பட்ட நகர்ப்புற சொத்துகளைப் பார்க்க ஒரு சாலையைத் தேர்ந்தெடுக்கவும்...',
  'Analyze street': 'தெருவைப் பகுப்பாய்வு செய்',
  'Cancel selection': 'தேர்வை ரத்துசெய்',
  'Cancel': 'ரத்துசெய்',
  'View': 'காண்க',
  'View evidence': 'ஆதாரத்தைப் பார்',
  'Evidence': 'ஆதாரம்',
  'Evidence records': 'ஆதாரப் பதிவுகள்',
  'Evidence contribution': 'ஆதாரப் பங்களிப்பு',
  'Evidence & Human Review': 'ஆதாரம் மற்றும் மனித மதிப்பாய்வு',
  'Review': 'மதிப்பாய்வு',
  'Reviewed': 'மதிப்பாய்வு செய்யப்பட்டது',
  'Needs review': 'மதிப்பாய்வு தேவை',
  'Review status': 'மதிப்பாய்வு நிலை',
  'Review evidence / reason': 'ஆதாரம் / காரணத்தை மதிப்பாய்வு செய்',
  'Approve': 'ஒப்புதல் அளி',
  'Reject': 'நிராகரி',
  'Reopen': 'மீண்டும் திற',
  'Status': 'நிலை',
  'Draft': 'வரைவு',
  'Pending': 'நிலுவையில்',
  'Processed': 'செயலாக்கப்பட்டது',
  'Analysed': 'பகுப்பாய்வு செய்யப்பட்டது',
  'Matched': 'பொருத்தப்பட்டது',
  'Unmatched': 'பொருந்தாதது',
  'Comparison': 'ஒப்பீடு',
  'Comparison required': 'ஒப்பீடு தேவை',
  'Confidence': 'நம்பகத்தன்மை',
  'Confidence (0–1)': 'நம்பகத்தன்மை (0–1)',
  'Match Confidence': 'பொருத்த நம்பகத்தன்மை',
  'Match Status': 'பொருத்த நிலை',
  'Not available': 'கிடைக்கவில்லை',
  'Not analyzed': 'பகுப்பாய்வு செய்யப்படவில்லை',
  'Unknown': 'தெரியவில்லை',
  'Uncertain': 'உறுதியற்றது',
  'Other': 'மற்றவை',
  'Total': 'மொத்தம்',
  'Coverage': 'பரவல்',
  'Purpose': 'நோக்கம்',
  'Features': 'அம்சங்கள்',
  'Object': 'பொருள்',
  'Model': 'மாதிரி',
  'Model version': 'மாதிரி பதிப்பு',
  'Model note': 'மாதிரிக் குறிப்பு',
  'Analysis timestamp': 'பகுப்பாய்வு நேரம்',
  'Observation Date': 'கண்காணிப்பு தேதி',
  'Observation ID': 'கண்காணிப்பு அடையாள எண்',
  'Observation records': 'கண்காணிப்புப் பதிவுகள்',
  'Street Asset Observations': 'தெருச் சொத்துக் கண்காணிப்புகள்',
  'Showing study-area totals. Choose an asset to display its markers, or analyze a street for street-only results.': 'ஆய்வுப் பகுதியின் மொத்தங்கள் காட்டப்படுகின்றன. குறியீடுகளைக் காட்ட ஒரு சொத்தைத் தேர்ந்தெடுக்கவும் அல்லது தெருவுக்கான முடிவுகளுக்கு அந்தத் தெருவைப் பகுப்பாய்வு செய்யவும்.',
  'asset types': 'சொத்து வகைகள்',
  'Selected observation': 'தேர்ந்தெடுக்கப்பட்ட கண்காணிப்பு',
  'Query results': 'வினவல் முடிவுகள்',
  'Download Report': 'அறிக்கையைப் பதிவிறக்கு',
  'Your PDF will include:': 'உங்கள் PDF-ல் இடம்பெறுபவை:',
  'Select the dashboard information to include in the PDF.': 'PDF-ல் சேர்க்க வேண்டிய கட்டுப்பாட்டுப் பலகை தகவலைத் தேர்ந்தெடுக்கவும்.',
  'Building': 'கட்டிடம்',
  'Buildings': 'கட்டிடங்கள்',
  'Property': 'சொத்து',
  'Property Record': 'சொத்துப் பதிவு',
  'Property Matching': 'சொத்துப் பொருத்தம்',
  'Property match': 'சொத்துப் பொருத்தம்',
  'Find a property reference': 'சொத்துக் குறிப்பைத் தேடு',
  'Parcel discovery': 'நிலப்பகுதி கண்டறிதல்',
  'Parcels': 'நிலப்பகுதிகள்',
  'Visible floors': 'காணக்கூடிய மாடிகள்',
  'Displayed building sightings': 'காட்டப்படும் கட்டிடக் காட்சிகள்',
  'Sightings by inferred use': 'ஊகிக்கப்பட்ட பயன்பாட்டின்படி காட்சிகள்',
  'Residential': 'குடியிருப்பு',
  'Commercial': 'வணிகம்',
  'Residential + Commercial': 'குடியிருப்பு மற்றும் வணிகம்',
  'Mixed use': 'கலப்பு பயன்பாடு',
  'Religious': 'வழிபாட்டுத் தலங்கள்',
  'Educational': 'கல்விக்கூடங்கள்',
  'Government Building': 'அரசு கட்டிடம்',
  'Visible Signage / OCR': 'பெயர்ப் பலகைகள்',
  'Industrial': 'தொழில்துறை',
  'Institutional': 'நிறுவனப் பயன்பாடு',
  'Building footprint comparison': 'கட்டிடத் தட ஒப்பீடு',
  'Approx. footprint': 'தோராயமான கட்டிடத் தடம்',
  'Open Buildings footprints': 'Open Buildings கட்டிடத் தடங்கள்',
  'OSM footprints': 'OSM கட்டிடத் தடங்கள்',
  'Open Buildings matched in OSM': 'OSM-இல் பொருந்திய Open Buildings',
  'OSM matched in Open Buildings': 'Open Buildings-இல் பொருந்திய OSM',
  'Only in Open Buildings': 'Open Buildings-இல் மட்டும்',
  'Only in OSM': 'OSM-இல் மட்டும்',
  'Open Buildings vs OpenStreetMap · study area': 'Open Buildings மற்றும் OpenStreetMap · ஆய்வுப் பகுதி',
  'Select a footprint on the map': 'வரைபடத்தில் ஒரு கட்டிடத் தடத்தைத் தேர்ந்தெடுக்கவும்',
  'Asset': 'சொத்து',
  'Assets': 'சொத்துகள்',
  'Asset type': 'சொத்து வகை',
  'Asset category': 'சொத்து வகைப்பாடு',
  'Observed total': 'கண்காணிக்கப்பட்ட மொத்தம்',
  'Observed inventory by asset type': 'சொத்து வகைப்படி கண்காணிக்கப்பட்ட இருப்புப் பட்டியல்',
  'Saved records by model': 'மாதிரிப்படி சேமிக்கப்பட்ட பதிவுகள்',
  'Saved records': 'சேமிக்கப்பட்ட பதிவுகள்',
  'Saved': 'சேமிக்கப்பட்டவை',
  'Observations': 'கண்காணிப்புகள்',
  'Saved urban asset matches': 'சேமிக்கப்பட்ட நகர்ப்புற சொத்துப் பொருத்தங்கள்',
  'Verified unique assets': 'சரிபார்க்கப்பட்ட தனித்துவமான சொத்துகள்',
  'Physical asset identity': 'நிகழ் சொத்து அடையாளம்',
  'Verified physical asset location': 'சரிபார்க்கப்பட்ட நிகழ் சொத்து இடம்',
  'Street light': 'தெருவிளக்கு',
  'Street Light': 'தெருவிளக்கு',
  'Electric pole': 'மின்கம்பம்',
  'Electric Pole': 'மின்கம்பம்',
  'Transformer': 'மின்மாற்றி',
  'Road sign': 'சாலை அடையாளப் பலகை',
  'Road Signs': 'சாலை அடையாளப் பலகைகள்',
  'Street board': 'தெருப் பெயர்ப் பலகை',
  'Street & Name Board': 'தெரு மற்றும் பெயர்ப் பலகை',
  'Road Features': 'சாலை அம்சங்கள்',
  'Road Condition': 'சாலை நிலை',
  'Trees': 'மரங்கள்',
  'Accessibility': 'அணுகல் வசதி',
  'Infrastructure Condition': 'உள்கட்டமைப்பு நிலை',
  'Infrastructure Gap Analysis': 'உள்கட்டமைப்பு இடைவெளிப் பகுப்பாய்வு',
  'Maintenance': 'பராமரிப்பு',
  'Field Verification': 'களச் சரிபார்ப்பு',
  'Dustbin': 'குப்பைத்தொட்டி',
  'Tree': 'மரம்',
  'Complaint': 'புகார்',
  'Issue': 'சிக்கல்',
  'Public complaints & reported issues': 'பொதுமக்கள் புகார்கள் மற்றும் தெரிவிக்கப்பட்ட சிக்கல்கள்',
  'Citizen service monitoring': 'குடிமக்கள் சேவை கண்காணிப்பு',
  'Register not connected': 'பதிவேடு இணைக்கப்படவில்லை',
  'No complaint records are available in this workspace.': 'இந்தப் பணியகத்தில் புகார் பதிவுகள் எதுவும் இல்லை.',
  'Connect a grievance or citizen-service register to show who reported an issue, the affected street and asset, complaint details, received date, and resolution status.': 'சிக்கலைத் தெரிவித்தவர், பாதிக்கப்பட்ட தெரு மற்றும் சொத்து, புகார் விவரங்கள், பெறப்பட்ட தேதி மற்றும் தீர்வு நிலையை காட்ட பொதுமக்கள் குறைதீர் அல்லது குடிமக்கள் சேவைப் பதிவேட்டை இணைக்கவும்.',
  'Solar Intelligence': 'சூரிய ஆற்றல் நுண்ணறிவு',
  'Solar Potential': 'சூரிய மின்சார சாத்தியம்',
  'Solar Detection': 'சூரியத் தகடு கண்டறிதல்',
  'Solar already installed': 'சூரியத் தகடுகள் ஏற்கனவே நிறுவப்பட்டுள்ளன',
  'Solar is already installed': 'சூரியத் தகடுகள் ஏற்கனவே நிறுவப்பட்டுள்ளன',
  'Solar panel status': 'சூரியத் தகடு நிலை',
  'Panels visible': 'தகடுகள் காணப்படுகின்றன',
  'No panels visible': 'தகடுகள் காணப்படவில்லை',
  'No panels visible in reviewed imagery': 'மதிப்பாய்வு செய்த படங்களில் தகடுகள் காணப்படவில்லை',
  'Approx. visible panel count': 'தோராயமாகக் காணப்படும் தகடுகளின் எண்ணிக்கை',
  'Reviewed for solar': 'சூரிய ஆற்றலுக்காக மதிப்பாய்வு செய்யப்பட்டது',
  'Solar review status': 'சூரிய ஆற்றல் மதிப்பாய்வு நிலை',
  'Rooftop review records are unavailable.': 'கூரை மதிப்பாய்வுப் பதிவுகள் கிடைக்கவில்லை.',
  'ROOFTOP INTELLIGENCE': 'கூரை நுண்ணறிவு',
  'Roof shape': 'கூரை வடிவம்',
  'Roof material': 'கூரைப் பொருள்',
  'Roof review status': 'கூரை மதிப்பாய்வு நிலை',
  'Modeled roof type': 'மாதிரியாக்கப்பட்ட கூரை வகை',
  'Flat': 'தட்டையானது',
  'Sloped': 'சாய்வானது',
  'Complex': 'சிக்கலானது',
  'Concrete': 'கான்கிரீட்',
  'Metal': 'உலோகம்',
  'Structural suitability': 'கட்டமைப்புப் பொருத்தம்',
  'Open space': 'திறந்த வெளி',
  'Select a highlighted open space on the map': 'வரைபடத்தில் தனிப்படுத்தப்பட்ட திறந்த வெளியைத் தேர்ந்தெடுக்கவும்',
  'Large-array candidates': 'பெரிய சூரியத் தொகுதி வாய்ப்புகள்',
  'Large-array screen': 'பெரிய சூரியத் தொகுதி ஆய்வு',
  'AI-assisted coarse screening': 'AI உதவியுடன் தொடக்கநிலை ஆய்வு',
  'AI-ANALYZED BUILDINGS': 'AI பகுப்பாய்வு செய்த கட்டிடங்கள்',
  'TOTAL MAPPED BUILDINGS': 'வரைபடமிட்ட மொத்த கட்டிடங்கள்',
  'MODELED FLAT ROOFTOPS': 'மாதிரியாக்கப்பட்ட தட்டைக் கூரைகள்',
  'MODELED SLOPED ROOFTOPS': 'மாதிரியாக்கப்பட்ட சாய்வுக் கூரைகள்',
  'MODELED COMPLEX ROOFTOPS': 'மாதிரியாக்கப்பட்ட சிக்கலான கூரைகள்',
  'NOT DETERMINED': 'தீர்மானிக்கப்படவில்லை',
  'Full study-area asset analysis': 'முழு ஆய்வுப் பகுதி சொத்துப் பகுப்பாய்வு',
  'Review inventory coverage and decide where field verification is required.': 'இருப்புப் பட்டியல் பரவலை மதிப்பாய்வு செய்து களச் சரிபார்ப்பு தேவைப்படும் இடங்களைத் தீர்மானிக்கவும்.',
  'Counts are saved model sightings and may include duplicates. Map sightings hide likely duplicates; the heuristic can hide distinct assets and does not establish identity.': 'இந்த எண்ணிக்கைகள் சேமிக்கப்பட்ட மாதிரிக் கண்டறிதல்கள்; நகல் பதிவுகள் இருக்கலாம். வரைபடம் சாத்தியமான நகல்களை மறைக்கிறது; இந்த முறை தனித்த சொத்துகளையும் மறைக்கக்கூடும், மேலும் அடையாளத்தை உறுதிப்படுத்தாது.',
  'Study-area overview': 'ஆய்வுப் பகுதி மேலோட்டம்',
  'Selected administrative area': 'தேர்ந்தெடுக்கப்பட்ட நிர்வாகப் பகுதி',
  'Unavailable': 'கிடைக்கவில்லை',
  'Aggregate not connected': 'ஒருங்கிணைந்த தரவு இணைக்கப்படவில்லை',
  'Operational summary': 'செயல்பாட்டு சுருக்கம்',
  'No street batch selected': 'தெருத் தொகுதி எதுவும் தேர்ந்தெடுக்கப்படவில்லை',
  'types with model count variance': 'வகைகளில் மாதிரி எண்ணிக்கை வேறுபாடு உள்ளது',
  'Old YOLO + new Nova Lite records': 'பழைய YOLO மற்றும் புதிய Nova Lite பதிவுகள்',
  'available after identity review': 'அடையாள மதிப்பாய்வுக்குப் பிறகு கிடைக்கும்',
  'No Active Survey Record': 'செயலில் உள்ள கள ஆய்வுப் பதிவு இல்லை',
  'Failed / skipped': 'தோல்வி / தவிர்க்கப்பட்டது',
  'Choose a model view. Select an asset type to show its saved map records.': 'ஒரு மாதிரிக் காட்சியைத் தேர்ந்தெடுக்கவும். சேமிக்கப்பட்ட வரைபடப் பதிவுகளைக் காட்ட சொத்து வகையைத் தேர்ந்தெடுக்கவும்.',
  'Combined': 'ஒருங்கிணைந்தது',
  'Both': 'இரண்டும்',
  'Filter charts by observation model': 'கண்காணிப்பு மாதிரிப்படி விளக்கப்படங்களை வடிகட்டு',
  'Observation volume in the selected model view': 'தேர்ந்தெடுக்கப்பட்ட மாதிரிக் காட்சியின் கண்காணிப்பு எண்ணிக்கை',
  'Study-area asset overview': 'ஆய்வுப் பகுதி சொத்து மேலோட்டம்',
  'Include old YOLO observations': 'பழைய YOLO கண்காணிப்புகளையும் சேர்',
  'Model variance is a quality-control signal. Review evidence before treating any count as an official asset total.': 'மாதிரி எண்ணிக்கை வேறுபாடு தரக் கட்டுப்பாட்டிற்கான ஒரு குறியீடு. எந்த எண்ணிக்கையையும் அதிகாரப்பூர்வ சொத்து மொத்தமாகக் கருதுவதற்கு முன் ஆதாரத்தை மதிப்பாய்வு செய்யவும்.',
  'Use model comparison to identify categories that need evidence review. A difference does not by itself prove a missing or damaged asset.': 'ஆதார மதிப்பாய்வு தேவைப்படும் வகைகளை அடையாளம் காண மாதிரி ஒப்பீட்டைப் பயன்படுத்தவும். வேறுபாடு மட்டும் ஒரு சொத்து காணாமல் போனதையோ சேதமடைந்ததையோ நிரூபிக்காது.',
  'Inventory views use saved observations only and never trigger model inference. No detections or property records are fabricated.': 'இருப்புப் பட்டியல் காட்சிகள் சேமிக்கப்பட்ட கண்காணிப்புகளை மட்டுமே பயன்படுத்தும்; புதிய மாதிரி பகுப்பாய்வை இயக்காது. கண்டறிதல்களோ சொத்துப் பதிவுகளோ உருவாக்கிப் புனையப்படுவதில்லை.',
  'Survey': 'கள ஆய்வு',
  'Survey completion': 'கள ஆய்வு நிறைவு',
  'Survey processing status': 'கள ஆய்வு செயலாக்க நிலை',
  'Batch status': 'தொகுதி செயலாக்க நிலை',
  'Start full-area analysis': 'முழுப் பகுதி பகுப்பாய்வைத் தொடங்கு',
  'Preview coverage and request budget': 'பரவல் மற்றும் கோரிக்கை அளவை முன்னோட்டமிடு',
  'Pause after current image': 'தற்போதைய படத்திற்குப் பிறகு இடைநிறுத்து',
  'Resume pending views': 'நிலுவைக் காட்சிகளைத் தொடரு',
  'Hide results (does not stop analysis)': 'முடிவுகளை மறை (பகுப்பாய்வு நிறுத்தப்படாது)',
  'Previous': 'முந்தையது',
  'Next': 'அடுத்தது',
  'Loading footprint comparison…': 'கட்டிடத் தட ஒப்பீடு ஏற்றப்படுகிறது…',
  'Loading review queue…': 'மதிப்பாய்வுப் பட்டியல் ஏற்றப்படுகிறது…',
  'Loading rooftop review records…': 'கூரை மதிப்பாய்வுப் பதிவுகள் ஏற்றப்படுகின்றன…',
  'Building observations could not be loaded.': 'கட்டிடக் கண்காணிப்புகளை ஏற்ற முடியவில்லை.',
  'No roads are currently available inside the study area.': 'ஆய்வுப் பகுதிக்குள் தற்போது சாலைகள் எதுவும் கிடைக்கவில்லை.',
  'No property or matching data has been returned for this search.': 'இந்தத் தேடலுக்கான சொத்து அல்லது பொருத்தத் தரவு கிடைக்கவில்லை.',
  'Select or search for a property to view record comparison.': 'பதிவு ஒப்பீட்டைக் காண ஒரு சொத்தைத் தேர்ந்தெடுக்கவும் அல்லது தேடவும்.',
  'Inventory model': 'இருப்புப் பட்டியல் மாதிரி',
  'YOLO observations': 'YOLO கண்காணிப்புகள்',
  'Nova Lite observations': 'Nova Lite கண்காணிப்புகள்',
  'Overall detections': 'மொத்த கண்டறிதல்கள்',
  'Category-level evidence comparison': 'வகை அளவிலான ஆதார ஒப்பீடு',
  'Largest differences between model counts': 'மாதிரி எண்ணிக்கைகளின் பெரிய வேறுபாடுகள்',
  'Variance': 'வேறுபாடு',
  'Verification priority': 'சரிபார்ப்பு முன்னுரிமை',
  'Use differences to plan desk review or field checks': 'வேறுபாடுகளைக் கொண்டு அலுவலக மதிப்பாய்வு அல்லது களச் சரிபார்ப்பைத் திட்டமிடவும்',
  'Administrative drill-down': 'நிர்வாக நிலை விவரப் பார்வை',
  'District': 'மாவட்டம்',
  'Taluk': 'வட்டம்',
  'Village / Locality': 'கிராமம் / வட்டாரம்',
  'District → Taluk → Village → Street': 'மாவட்டம் → வட்டம் → கிராமம் → தெரு',
  'Street-wise results': 'தெருவாரியான முடிவுகள்',
  'Street-wise review register': 'தெருவாரியான மதிப்பாய்வுப் பதிவேடு',
  'Unmatched buildings by street': 'தெருவாரியாகப் பொருந்தாத கட்டிடங்கள்',
  'Priority matches': 'முன்னுரிமைப் பொருத்தங்கள்',
  'OCR': 'எழுத்துணர்தல் (OCR)',
  'Imagery': 'படத் தரவு',
  'Imagery date (only if reliable)': 'படத் தேதி (நம்பகமானால் மட்டும்)',
  'Notes': 'குறிப்புகள்',
  'Material guess': 'பொருள் குறித்த மதிப்பீடு',
  'Original source ID': 'மூல ஆதார அடையாள எண்',
  'Original corridor': 'மூல வழித்தடம்',
  'Platform': 'தளம்',
  'Platform capabilities': 'தளத்தின் திறன்கள்',
  'About': 'பற்றி',
  'Use cases': 'பயன்பாடுகள்',
}

const TAMIL_TRANSLATIONS_BY_LOWERCASE = new Map(
  Object.entries(TAMIL_TRANSLATIONS).map(([source, translated]) => [
    source.toLocaleLowerCase('en-US'),
    translated,
  ]),
)

const TAMIL_PHRASE_REPLACEMENTS = Object.entries(TAMIL_TRANSLATIONS)
  .filter(([source]) => source.includes(' '))
  .sort(([left], [right]) => right.length - left.length)

function escapeRegularExpression(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

const TAMIL_PATTERNS: Array<[RegExp, string]> = [
  [/Ward\s+(\d+)/i, 'வார்டு $1'],
  [/^Page\s+(\d+)\s+of\s+(\d+)$/i, 'பக்கம் $1 / $2'],
  [/^(\d+)\s+records?$/i, '$1 பதிவுகள்'],
  [/^Area run #(\d+):\s*(.+)$/i, 'பகுதி இயக்கம் #$1: $2'],
  [/^Asset\s+(.+)$/i, 'சொத்து $1'],
  [/^Job\s+(.+):\s*(.+)$/i, 'பணி $1: $2'],
  [/^Results for\s+(.+)\s+only$/i, '$1-க்கான முடிவுகள் மட்டும்'],
  [/^Road IDs:\s*(.+)$/i, 'சாலை அடையாள எண்கள்: $1'],
  [/^Processed\s+(\d+)$/i, 'செயலாக்கப்பட்டது $1'],
  [/^Pending\s+(\d+)$/i, 'நிலுவையில் $1'],
  [/^Failed \/ skipped\s+(\d+)$/i, 'தோல்வி / தவிர்க்கப்பட்டது $1'],
  [/^Viewpoints processed$/i, 'செயலாக்கப்பட்ட பார்வைப் புள்ளிகள்'],
  [/^Approx\. coverage \(%\)$/i, 'தோராயமான பரவல் (%)'],
]

const TRANSLATABLE_ATTRIBUTES = ['aria-label', 'placeholder', 'title'] as const

type RenderedTextState = {
  source: string
  rendered: string
}

const textState = new WeakMap<Text, RenderedTextState>()
const attributeState = new WeakMap<Element, Map<string, RenderedTextState>>()

function preserveWhitespace(source: string, translated: string): string {
  const leading = source.match(/^\s*/)?.[0] ?? ''
  const trailing = source.match(/\s*$/)?.[0] ?? ''
  return `${leading}${translated}${trailing}`
}

export function translateWorkspaceText(value: string, language: WorkspaceLanguage): string {
  if (language === 'en') return value
  const normalized = value.trim()
  if (!normalized) return value
  const direct = TAMIL_TRANSLATIONS[normalized]
  if (direct) return preserveWhitespace(value, direct)
  const caseInsensitive = TAMIL_TRANSLATIONS_BY_LOWERCASE.get(
    normalized.toLocaleLowerCase('en-US'),
  )
  if (caseInsensitive) return preserveWhitespace(value, caseInsensitive)
  for (const [pattern, replacement] of TAMIL_PATTERNS) {
    if (pattern.test(normalized)) {
      return preserveWhitespace(value, normalized.replace(pattern, replacement))
    }
  }
  let partiallyTranslated = normalized
  for (const [source, translated] of TAMIL_PHRASE_REPLACEMENTS) {
    partiallyTranslated = partiallyTranslated.replace(
      new RegExp(escapeRegularExpression(source), 'gi'),
      translated,
    )
  }
  if (partiallyTranslated !== normalized) {
    return preserveWhitespace(value, partiallyTranslated)
  }
  return value
}

function renderTextNode(node: Text, language: WorkspaceLanguage): void {
  const current = node.nodeValue ?? ''
  const previous = textState.get(node)
  const source = previous && current === previous.rendered ? previous.source : current
  const rendered = translateWorkspaceText(source, language)
  textState.set(node, { source, rendered })
  if (current !== rendered) node.nodeValue = rendered
}

function renderAttributes(element: Element, language: WorkspaceLanguage): void {
  const states = attributeState.get(element) ?? new Map<string, RenderedTextState>()
  for (const name of TRANSLATABLE_ATTRIBUTES) {
    const current = element.getAttribute(name)
    if (current == null) continue
    const previous = states.get(name)
    const source = previous && current === previous.rendered ? previous.source : current
    const rendered = translateWorkspaceText(source, language)
    states.set(name, { source, rendered })
    if (current !== rendered) element.setAttribute(name, rendered)
  }
  attributeState.set(element, states)
}

function renderTree(root: Node, language: WorkspaceLanguage): void {
  if (root.nodeType === Node.TEXT_NODE) {
    renderTextNode(root as Text, language)
    return
  }
  if (root.nodeType !== Node.ELEMENT_NODE) return
  const element = root as Element
  if (element.closest('[data-no-translate="true"]')) return
  renderAttributes(element, language)
  element.childNodes.forEach((child) => renderTree(child, language))
}

export function observeWorkspaceLanguage(
  root: HTMLElement,
  language: WorkspaceLanguage,
): () => void {
  renderTree(root, language)
  const observer = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      if (mutation.type === 'characterData') renderTree(mutation.target, language)
      if (mutation.type === 'attributes') renderAttributes(mutation.target as Element, language)
      mutation.addedNodes.forEach((node) => renderTree(node, language))
    }
  })
  observer.observe(root, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: [...TRANSLATABLE_ATTRIBUTES],
  })
  return () => observer.disconnect()
}
