import { useState } from 'react'
import Trash3 from 'reicon-react/icons/Trash3'
import { useAdminUsers } from '@/api/queries'
import { useAdminDeleteUser, useAdminUpdateUserRole } from '@/api/mutations'
import { useAuthStore } from '@/stores/authStore'
import { Pagination } from '@/components/ui/Pagination'
import { Skeleton } from '@/components/ui/skeleton'
import { Select } from '@/components/ui/select'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { IconFrame } from '@/components/ui/IconFrame'
import { toast } from '@/lib/toast'
import { formatDateTime } from '@/lib/utils'

const roleOptions = [
  { value: 'user', label: '普通用户' },
  { value: 'admin', label: '管理员' },
]

export default function AdminUsersPage() {
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [deleteTarget, setDeleteTarget] = useState<number | null>(null)
  const { data, isLoading } = useAdminUsers(page, pageSize)
  const { user: currentUser } = useAuthStore()
  const updateRole = useAdminUpdateUserRole()
  const deleteUser = useAdminDeleteUser()

  const handleRoleChange = async (userId: number, role: string) => {
    try {
      await updateRole.mutateAsync({ userId, role })
      toast.success('角色已更新')
    } catch {
      toast.error('角色更新失败')
    }
  }

  const handleDelete = async () => {
    if (deleteTarget === null) return
    try {
      await deleteUser.mutateAsync(deleteTarget)
      toast.success('用户已删除')
    } catch {
      toast.error('删除失败')
    } finally {
      setDeleteTarget(null)
    }
  }

  return (
    <div className="flex flex-1 flex-col gap-8">
      <h1 className="text-2xl font-semibold tracking-tight text-foreground">用户管理</h1>

      <div className="overflow-hidden rounded-xl border border-border bg-card">
        {isLoading ? (
          <div className="space-y-3 p-6">
            {[...Array(5)].map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : (
          <>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs font-medium text-muted-foreground">
                  <th className="px-6 py-4">ID</th>
                  <th className="px-6 py-4">用户名</th>
                  <th className="px-6 py-4">邮箱</th>
                  <th className="px-6 py-4">角色</th>
                  <th className="px-6 py-4">注册时间</th>
                  <th className="w-1 whitespace-nowrap px-6 py-4 text-center">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data?.items?.map((user) => {
                  const isSelf = user.id === currentUser?.id
                  return (
                    <tr key={user.id} className="group transition-colors hover:bg-accent/50">
                      <td className="px-6 py-4 text-muted-foreground">{user.id}</td>
                      <td className="px-6 py-4 font-medium text-foreground">
                        {user.username}
                        {isSelf && <span className="ml-2 text-xs text-muted-foreground">（我）</span>}
                      </td>
                      <td className="px-6 py-4 text-muted-foreground">{user.email}</td>
                      <td className="px-6 py-4">
                        <Select
                          size="sm"
                          className="w-32"
                          value={user.role}
                          onChange={(role) => handleRoleChange(user.id, role)}
                          options={roleOptions}
                        />
                      </td>
                      <td className="whitespace-nowrap px-6 py-4 text-muted-foreground">{formatDateTime(user.created_at)}</td>
                      <td className="w-1 whitespace-nowrap px-6 py-4 text-center">
                        <Button
                          variant="ghost"
                          size="icon"
                          className="text-muted-foreground opacity-0 transition-opacity hover:text-destructive group-hover:opacity-100 group-focus-within:opacity-100"
                          onClick={() => setDeleteTarget(user.id)}
                          disabled={isSelf}
                          title={isSelf ? '不能删除当前登录账号' : '删除用户'}
                        >
                          <IconFrame icon={Trash3} />
                        </Button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {data && data.total > 0 && (
              <Pagination
                page={page}
                pageSize={pageSize}
                total={data.total}
                onPageChange={setPage}
                onPageSizeChange={(s) => {
                  setPageSize(s)
                  setPage(1)
                }}
              />
            )}
          </>
        )}
      </div>

      <ConfirmDialog
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleDelete}
        title="删除用户"
        description="删除后该用户将无法登录。确定删除？"
        confirmText="删除"
        destructive
        loading={deleteUser.isPending}
      />
    </div>
  )
}
