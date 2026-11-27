export type RecognitionErrorCode =
  | 'aborted'
  | 'audio-capture'
  | 'bad-grammar'
  | 'language-not-supported'
  | 'network'
  | 'no-speech'
  | 'not-allowed'
  | 'service-not-allowed'
  | string

type RecognitionAlternative = { transcript: string }
type RecognitionResult = ArrayLike<RecognitionAlternative> & { isFinal: boolean }
type RecognitionEvent = { resultIndex: number; results: ArrayLike<RecognitionResult> }
type RecognitionErrorEvent = { error: RecognitionErrorCode }

export type BrowserSpeechRecognition = {
  continuous: boolean
  interimResults: boolean
  lang: string
  onend: (() => void) | null
  onerror: ((event: RecognitionErrorEvent) => void) | null
  onresult: ((event: RecognitionEvent) => void) | null
  start: () => void
  stop: () => void
  abort: () => void
}

type RecognitionConstructor = new () => BrowserSpeechRecognition

function constructor(): RecognitionConstructor | null {
  const speechWindow = window as typeof window & {
    SpeechRecognition?: RecognitionConstructor
    webkitSpeechRecognition?: RecognitionConstructor
  }
  return speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition ?? null
}

export function speechRecognitionSupported(): boolean {
  return constructor() !== null
}

export function createSpeechRecognition(
  locale: string,
  handlers: {
    onTranscript: (finalText: string, interimText: string) => void
    onError: (code: RecognitionErrorCode) => void
    onEnd: () => void
  },
): BrowserSpeechRecognition {
  const Recognition = constructor()
  if (!Recognition) throw new Error('Speech recognition is not supported by this browser.')
  const recognition = new Recognition()
  recognition.continuous = false
  recognition.interimResults = true
  recognition.lang = locale
  recognition.onresult = (event) => {
    let finalText = ''
    let interimText = ''
    for (let index = event.resultIndex; index < event.results.length; index += 1) {
      const result = event.results[index]
      const transcript = result?.[0]?.transcript ?? ''
      if (result?.isFinal) finalText += transcript
      else interimText += transcript
    }
    handlers.onTranscript(finalText.trim(), interimText.trim())
  }
  recognition.onerror = (event) => handlers.onError(event.error)
  recognition.onend = handlers.onEnd
  return recognition
}

export function recognitionErrorMessage(code: RecognitionErrorCode): string {
  if (code === 'not-allowed' || code === 'service-not-allowed') {
    return 'Microphone access was denied. Allow microphone access or type your question.'
  }
  if (code === 'audio-capture') return 'No microphone was found.'
  if (code === 'network') return 'Speech recognition could not reach the browser speech service.'
  if (code === 'no-speech') return 'No speech was detected. Please try again.'
  if (code === 'language-not-supported') return 'The selected speech language is not supported by this browser.'
  if (code === 'aborted') return ''
  return 'Voice input could not be captured. Please try again or type your question.'
}
