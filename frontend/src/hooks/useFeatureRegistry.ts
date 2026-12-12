'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { systemApi, ApiError } from '@/services/api'
import { resolveFeatureRequestStatus } from '@/hooks/featureRequestStatus'
import type { FeatureHealth, FeatureId, FeatureRegistryResponse } from '@/types'

let _featureCache: FeatureRegistryResponse | null = null
let cacheGeneration = 0
export function resetFeatureCache() { _featureCache = null; cacheGeneration++ }

export function useFeatureRegistry() {
  const [data, setData]       = useState<FeatureRegistryResponse | null>(_featureCache)
  const [loading, setLoading] = useState(_featureCache === null)
  const [error, setError]     = useState<string | null>(null)
  const [stale, setStale]     = useState(false)
  const alive = useRef(true)
  const generation = useRef(0)
  const invalidate = useCallback(() => { generation.current++ }, [])

  const refetch = useCallback(async () => {
    const request = ++generation.current
    const scope = cacheGeneration
    setLoading(_featureCache === null)
    setError(null)

    try {
      const next = await systemApi.getFeatures()
      if (!alive.current || request !== generation.current || scope !== cacheGeneration) return
      _featureCache = next
      setData(next)
      setStale(false)
    } catch (err) {
      if (!alive.current || request !== generation.current || scope !== cacheGeneration) return
      const message = err instanceof ApiError
        ? err.friendlyMessage
        : err instanceof Error
          ? err.message
          : 'Could not load feature registry.'
      setError(message)
      if (_featureCache) {
        setStale(true)
      }
    } finally {
      if (alive.current && request === generation.current && scope === cacheGeneration) setLoading(false)
    }
  }, [])

  useEffect(() => {
    alive.current = true
    void refetch()
    return () => { alive.current = false; invalidate() }
  }, [refetch, invalidate])

  const byId = useMemo(() => {
    const map = new Map<FeatureId, FeatureHealth>()
    for (const feature of data?.features ?? []) {
      map.set(feature.feature_id, feature)
    }
    return map
  }, [data])

  const isDisabled = useCallback((featureId?: FeatureId) => {
    if (!featureId) return false
    const feature = byId.get(featureId)
    return feature?.status === 'disabled'
  }, [byId])

  const status = resolveFeatureRequestStatus({
    loading,
    error,
    stale,
    hasData: data !== null,
  })

  return {
    data,
    features: data?.features ?? [],
    byId,
    loading,
    error,
    stale,
    status,
    refetch,
    isDisabled,
  }
}
