import { useCallback, useEffect, useRef, useState } from 'react'

export function useAudioPlayback() {
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [isPlaying, setIsPlaying] = useState(false)
  const [isPaused, setIsPaused] = useState(false)

  const stop = useCallback(() => {
    const audio = audioRef.current
    if (audio) {
      audio.pause()
      audio.currentTime = 0
      audioRef.current = null
    }
    window.speechSynthesis?.cancel()
    setIsPlaying(false)
    setIsPaused(false)
  }, [])

  const play = useCallback(async (source: string) => {
    stop()
    const audio = new Audio(source)
    audioRef.current = audio
    audio.onended = () => {
      audioRef.current = null
      setIsPlaying(false)
    }
    audio.onerror = () => {
      audioRef.current = null
      setIsPlaying(false)
    }
    setIsPlaying(true)
    setIsPaused(false)
    try {
      await audio.play()
    } catch (error) {
      setIsPlaying(false)
      throw error
    }
  }, [stop])

  const pause = useCallback(() => {
    if (!audioRef.current || audioRef.current.paused) return
    audioRef.current.pause()
    setIsPaused(true)
  }, [])

  const resume = useCallback(async () => {
    if (!audioRef.current || !audioRef.current.paused) return
    await audioRef.current.play()
    setIsPaused(false)
  }, [])

  useEffect(() => stop, [stop])
  return { isPlaying, isPaused, play, pause, resume, stop }
}
