import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import axios from 'axios'
import User from 'reicon-react/icons/User'
import Envelope from 'reicon-react/icons/Envelope'
import Lock from 'reicon-react/icons/Lock'
import Eye from 'reicon-react/icons/Eye'
import EyeOff from 'reicon-react/icons/EyeOff'
import AlertCircle from 'reicon-react/icons/AlertCircle'
import { useRegister } from '@/api/mutations'
import { BrandLogo } from '@/components/ui/BrandLogo'
import { Button } from '@/components/ui/button'
import { IconFrame } from '@/components/ui/IconFrame'
import { toast } from '@/lib/toast'

export default function RegisterPage() {
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const register = useRegister()
  const navigate = useNavigate()

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await register.mutateAsync({ username, email, password })
      toast.success('注册成功，请登录')
      navigate('/login')
    } catch (err) {
      if (axios.isAxiosError(err)) {
        setError(err.response?.data?.message || '注册失败')
      } else {
        setError('注册失败，请稍后重试')
      }
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4">
      <div className="w-full max-w-md">
        <div className="mb-8 text-center">
          <div className="mx-auto mb-4 flex justify-center">
            <BrandLogo size="lg" />
          </div>
          <h1 className="text-xl font-semibold text-foreground">创建新账号</h1>
        </div>

        <div className="rounded-2xl border border-border bg-card p-8">
          {error && (
            <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
              <IconFrame icon={AlertCircle} />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="relative">
              <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">
                <IconFrame icon={User} />
              </span>
              <input
                type="text"
                placeholder="用户名"
                className="h-10 w-full rounded-lg border border-input bg-transparent pl-10 pr-4 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-primary focus:ring-1 focus:ring-ring"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                autoFocus
              />
            </div>
            <div className="relative">
              <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">
                <IconFrame icon={Envelope} />
              </span>
              <input
                type="email"
                placeholder="邮箱"
                className="h-10 w-full rounded-lg border border-input bg-transparent pl-10 pr-4 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-primary focus:ring-1 focus:ring-ring"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="relative">
              <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">
                <IconFrame icon={Lock} />
              </span>
              <input
                type={showPassword ? 'text' : 'password'}
                placeholder="密码"
                className="h-10 w-full rounded-lg border border-input bg-transparent pl-10 pr-10 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-primary focus:ring-1 focus:ring-ring"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
              <button
                type="button"
                className="absolute right-2 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-lg text-muted-foreground hover:text-foreground"
                onClick={() => setShowPassword(!showPassword)}
                aria-label={showPassword ? '隐藏密码' : '显示密码'}
              >
                <IconFrame icon={showPassword ? EyeOff : Eye} />
              </button>
            </div>
            <Button type="submit" className="w-full" disabled={register.isPending}>
              {register.isPending ? '注册中...' : '注册'}
            </Button>
          </form>

          <p className="mt-6 text-center text-sm text-muted-foreground">
            已有账号？
            <Link to="/login" className="ml-1 text-primary hover:underline">
              返回登录
            </Link>
          </p>
        </div>
      </div>
    </div>
  )
}
