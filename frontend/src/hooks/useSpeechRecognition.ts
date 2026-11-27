import { useCallback, useEffect, useRef, useState } from 'react'
import {
  createSpeechRecognition,
  recognitionErrorMessage,
  speechRecognitionSupported,
  type BrowserSpeechRecognition,
} from '../services/speechRecognition'

export function useSpeechRecognition(locale: string, onFinalTranscript: (text: string) => void) {
  const [isListening, setIsListening] = useState(false)
  const [interimTranscript, setInterimTranscript] = useState('')
  const [error, setError] = useState('')
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null)
  const onFinalRef = useRef(onFinalTranscript)

  useEffect(() => {
    onFinalRef.current = onFinalTranscript
  }, [onFinalTranscript])

  const cancel = useCallback(() => {
    recognitionRef.current?.abort()
    recognitionRef.current = null
    setIsListening(false)
    setInterimTranscript('')
  }, [])

  const stop = useCallback(() => recognitionRef.current?.stop(), [])

  const start = useCallback(() => {
    if (recognitionRef.current) return
    setError('')
    setInterimTranscript('')
    try {
      const recognition = createSpeechRecognition(locale, {
        onTranscript: (finalText, interimText) => {
          setInterimTranscript(interimText)
          if (finalText) onFinalRef.current(finalText)
        },
        onError: (code) => {
          const message = recognitionErrorMessage(code)
          if (message) setError(message)
        },
        onEnd: () => {
          recognitionRef.current = null
          setIsListening(false)
          setInterimTranscript('')
        },
      })
      recognitionRef.current = recognition
      setIsListening(true)
      recognition.start()
    } catch (caught) {
      recognitionRef.current = null
      setIsListening(false)
      setError(caught instanceof Error ? caught.message : 'Voice input could not start.')
    }
  }, [locale])

  useEffect(() => cancel, [cancel])

  return {
    supported: speechRecognitionSupported(),
    isListening,
    interimTranscript,
    error,
    start,
    stop,
    cancel,
  }
}
