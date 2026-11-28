import { useState, type ComponentType } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import Home from 'reicon-react/icons/Home'
import DocumentText from 'reicon-react/icons/DocumentText'
import Add from 'reicon-react/icons/Add'
import Setting2 from 'reicon-react/icons/Setting2'
import ShieldCheck from 'reicon-react/icons/ShieldCheck'
import Checklist from 'reicon-react/icons/Checklist'
import Users from 'reicon-react/icons/Users'
import Activity from 'reicon-react/icons/Activity'
import Logout from 'reicon-react/icons/Logout'
import Moon from 'reicon-react/icons/Moon'
import Sun from 'reicon-react/icons/Sun'
import SidebarLeft2 from 'reicon-react/icons/SidebarLeft2'
import SidebarRight2 from 'reicon-react/icons/SidebarRight2'
import Trash3 from 'reicon-react/icons/Trash3'
import { useAuthStore } from '@/stores/authStore'
import { useUIStore } from '@/stores/uiStore'
import { useReports } from '@/api/queries'
import { useDeleteReport } from '@/api/mutations'
import { BrandLogo } from '@/components/ui/BrandLogo'
import { ConfirmDialog } from '@/components/ui/dialog'
import { IconFrame, type UniformIconProps } from '@/components/ui/IconFrame'
import { toast } from '@/lib/toast'
import { cn } from '@/lib/utils'
import { SYSTEM_NAME_SHORT } from '@/lib/constants'

const mainNavItems = [
  { path: '/dashboard', label: '仪表盘', icon: Home },
  { path: '/reports', label: '全部报告', icon: DocumentText },
  { path: '/settings', label: '设置', icon: Setting2 },
]

const adminNavItems = [
  { path: '/admin/dashboard', label: '管理仪表盘', icon: ShieldCheck },
  { path: '/admin/tasks', label: '任务管理', icon: Checklist },
  { path: '/admin/users', label: '用户管理', icon: Users },
  { path: '/admin/agents', label: 'Skill Pipeline', icon: Activity },
]

function statusDotClass(status: string): string {
  if (status === 'completed') return 'bg-success'
  if (status === 'failed') return 'bg-destructive'
  if (status === 'awaiting_approval') return 'bg-warning animate-pulse'
  if (status === 'running' || status === 'planning' || status === 'pending')
    return 'bg-primary animate-pulse'
  return 'bg-muted-foreground/50'
}

function NavLink({
  item,
  active,
  collapsed,
}: {
  item: { path: string; label: string; icon: ComponentType<UniformIconProps> }
  active: boolean
  collapsed: boolean
}) {
  return (
    <Link
      to={item.path}
      title={collapsed ? item.label : undefined}
      className={cn(
        'flex h-10 items-center rounded-lg text-sm transition-colors',
        collapsed ? 'mx-auto w-10 justify-center px-0' : 'w-full gap-3 px-3',
        active
          ? 'bg-accent font-medium text-foreground'
          : 'text-sidebar-foreground hover:bg-accent/60 hover:text-foreground'
      )}
    >
      <IconFrame icon={item.icon} />
      {!collapsed && <span className="truncate leading-none">{item.label}</span>}
    </Link>
  )
}

export function Sidebar() {
  const location = useLocation()
  const navigate = useNavigate()
  const { user, logout } = useAuthStore()
  const { theme, toggleTheme, sidebarCollapsed, toggleSidebar } = useUIStore()
  const { data: recentData } = useReports(1, 8)
  const deleteMutation = useDeleteReport()
  const [deleteTargetId, setDeleteTargetId] = useState<number | null>(null)

  const recentReports = Array.isArray(recentData?.items) ? recentData.items : []

  const allItems = [...mainNavItems, ...adminNavItems]
  const isViewingVisibleRecent =
    !sidebarCollapsed && recentReports.some((r) => location.pathname === `/reports/${r.id}`)
  const activePath =
    location.pathname === '/reports/new' || isViewingVisibleRecent
      ? undefined
      : allItems
          .filter((item) => location.pathname === item.path || location.pathname.startsWith(item.path + '/'))
          .sort((a, b) => b.path.length - a.path.length)[0]?.path

  const handleConfirmDelete = async () => {
    if (deleteTargetId === null) return
    const targetId = deleteTargetId
    try {
      await deleteMutation.mutateAsync(targetId)
      toast.success('报告已删除')
      if (location.pathname === `/reports/${targetId}`) {
        navigate('/dashboard')
      }
    } catch {
      toast.error('删除失败')
    } finally {
      setDeleteTargetId(null)
    }
  }

  return (
    <aside
      className={cn(
        'flex h-full shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200',
        sidebarCollapsed ? 'w-16' : 'w-64'
      )}
    >
      {/* 顶部品牌与侧栏折叠控制（展开与收起态均固定在顶部同一高度） */}
      <div className="flex h-16 shrink-0 items-center justify-between px-3">
        {sidebarCollapsed ? (
          <button
            type="button"
            onClick={toggleSidebar}
            className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg text-sidebar-foreground transition-colors hover:bg-accent hover:text-foreground"
            title="展开侧边栏"
            aria-label="展开侧边栏"
          >
            <IconFrame icon={SidebarRight2} />
          </button>
        ) : (
          <>
            <Link
              to="/dashboard"
              className="flex min-w-0 items-center gap-3 rounded-lg px-3 py-1 text-base font-semibold tracking-tight text-foreground"
            >
              <BrandLogo size="sm" className="h-6 w-6 rounded-lg" />
              <span className="truncate leading-none">{SYSTEM_NAME_SHORT}</span>
            </Link>
            <button
              type="button"
              onClick={toggleSidebar}
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sidebar-foreground transition-colors hover:bg-accent hover:text-foreground"
              title="收起侧边栏"
              aria-label="收起侧边栏"
            >
              <IconFrame icon={SidebarLeft2} />
            </button>
          </>
        )}
      </div>

      {/* 主新建入口 */}
      <div className="shrink-0 px-3 pb-3">
        <Link
          to="/reports/new"
          title="新建报告"
          className={cn(
            'flex h-10 items-center rounded-xl bg-primary text-sm font-medium text-primary-foreground transition-opacity hover:opacity-90',
            sidebarCollapsed ? 'mx-auto w-10 justify-center px-0' : 'w-full gap-3 px-3'
          )}
        >
          <IconFrame icon={Add} />
          {!sidebarCollapsed && <span className="leading-none">新建报告</span>}
        </Link>
      </div>

      {/* 静态主导航与管理导航 */}
      <div className="shrink-0 space-y-1 px-3">
        {mainNavItems.map((item) => (
          <NavLink
            key={item.path}
            item={item}
            active={item.path === activePath}
            collapsed={sidebarCollapsed}
          />
        ))}

        {user?.is_admin && (
          <div className="pt-3">
            {sidebarCollapsed ? (
              <div className="mx-2 mb-2 h-px bg-sidebar-border" />
            ) : (
              <div className="px-3 pb-2 text-xs font-medium text-muted-foreground">
                管理后台
              </div>
            )}
            <div className="space-y-1">
              {adminNavItems.map((item) => (
                <NavLink
                  key={item.path}
                  item={item}
                  active={item.path === activePath}
                  collapsed={sidebarCollapsed}
                />
              ))}
            </div>
          </div>
        )}
      </div>

      {/* 动态最近记录独立滚动区 */}
      {!sidebarCollapsed && recentReports.length > 0 ? (
        <div className="mt-4 flex min-h-0 flex-1 flex-col overflow-hidden">
          <div className="px-6 pb-2 text-xs font-medium text-muted-foreground">
            最近工作台
          </div>
          <nav className="scrollbar-thin flex-1 space-y-1 overflow-y-auto overflow-x-hidden px-3 pb-2">
            {recentReports.map((r) => {
              const target = `/reports/${r.id}`
              const isCurrent = location.pathname === target
              return (
                <div
                  key={r.id}
                  className={cn(
                    'group/recent flex h-9 items-center rounded-lg pr-1 transition-colors',
                    isCurrent
                      ? 'bg-accent font-medium text-foreground'
                      : 'text-sidebar-foreground hover:bg-accent/60 hover:text-foreground'
                  )}
                >
                  <Link
                    to={target}
                    className="flex h-full min-w-0 flex-1 items-center gap-3 pl-3 pr-1 text-sm"
                    title={r.title}
                  >
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center">
                      <span className={cn('h-2 w-2 rounded-full', statusDotClass(r.status))} />
                    </span>
                    <span className="truncate leading-none">{r.title}</span>
                  </Link>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.preventDefault()
                      e.stopPropagation()
                      setDeleteTargetId(r.id)
                    }}
                    className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground opacity-0 transition-opacity hover:bg-background/80 hover:text-destructive group-hover/recent:opacity-100 focus:opacity-100"
                    title="删除报告"
                    aria-label="删除报告"
                  >
                    <IconFrame icon={Trash3} />
                  </button>
                </div>
              )
            })}
          </nav>
        </div>
      ) : (
        <div className="flex-1" />
      )}

      {/* 底部主题切换与账户信息 */}
      <div className="shrink-0 space-y-1 border-t border-sidebar-border p-3">
        <button
          type="button"
          onClick={toggleTheme}
          title={theme === 'dark' ? '切换浅色模式' : '切换深色模式'}
          className={cn(
            'flex h-10 items-center rounded-lg text-sm text-sidebar-foreground transition-colors hover:bg-accent hover:text-foreground',
            sidebarCollapsed ? 'mx-auto w-10 justify-center px-0' : 'w-full gap-3 px-3'
          )}
        >
          <IconFrame icon={theme === 'dark' ? Sun : Moon} />
          {!sidebarCollapsed && <span className="leading-none">{theme === 'dark' ? '浅色模式' : '深色模式'}</span>}
        </button>

        {user && (
          sidebarCollapsed ? (
            <button
              type="button"
              onClick={logout}
              className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg text-sidebar-foreground transition-colors hover:bg-accent hover:text-foreground"
              title={`退出登录 (${user.username})`}
              aria-label="退出登录"
            >
              <IconFrame icon={Logout} />
            </button>
          ) : (
            <div className="group flex items-center gap-3 rounded-lg px-3 py-2">
              <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold text-foreground">
                {user.username.charAt(0).toUpperCase()}
              </div>
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium leading-tight text-foreground">{user.username}</div>
                <div className="truncate text-xs leading-tight text-muted-foreground">{user.email}</div>
              </div>
              <button
                type="button"
                onClick={logout}
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground opacity-0 transition-opacity hover:bg-accent hover:text-foreground group-hover:opacity-100 group-focus-within:opacity-100"
                title="退出登录"
                aria-label="退出登录"
              >
                <IconFrame icon={Logout} />
              </button>
            </div>
          )
        )}
      </div>

      <ConfirmDialog
        open={deleteTargetId !== null}
        onClose={() => setDeleteTargetId(null)}
        onConfirm={handleConfirmDelete}
        title="删除报告"
        description="删除后不可恢复，报告及其所有产物文件将一并移除。确定删除？"
        confirmText="删除"
        destructive
        loading={deleteMutation.isPending}
      />
    </aside>
  )
}
