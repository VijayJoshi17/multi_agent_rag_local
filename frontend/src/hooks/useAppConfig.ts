import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

/** Server capabilities (demo restrictions). Defaults to a normal, fully-enabled instance. */
export function useAppConfig() {
  const { data } = useQuery({ queryKey: ['config'], queryFn: api.config, staleTime: Infinity })
  return data ?? { demo: false, uploads: true, deletes: true, max_upload_mb: 25, llm_model: '', fallback_model: null }
}
