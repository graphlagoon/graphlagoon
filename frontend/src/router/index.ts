import { createRouter, createWebHistory } from 'vue-router';
import { useAuthStore } from '@/stores/auth';

// Use '/' for route base path - Vite's BASE_URL (/static/) is only for asset paths
const routerBase = window.__GRAPH_LAGOON_CONFIG__?.router_base || '/';

const router = createRouter({
  history: createWebHistory(routerBase),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      redirect: '/contexts',
    },
    {
      path: '/contexts',
      name: 'contexts',
      component: () => import('@/views/ContextsView.vue'),
    },
    {
      path: '/contexts/new',
      name: 'context-new',
      component: () => import('@/views/ContextNewView.vue'),
    },
    {
      path: '/contexts/:id',
      name: 'context',
      component: () => import('@/views/ContextView.vue'),
      props: true,
    },
    {
      path: '/explorations',
      name: 'explorations',
      component: () => import('@/views/ExplorationsView.vue'),
    },
    {
      path: '/investigations',
      name: 'investigations',
      component: () => import('@/views/InvestigationsView.vue'),
    },
    {
      path: '/investigations/:id',
      name: 'investigation',
      component: () => import('@/views/InvestigationView.vue'),
      props: true,
    },
    {
      // The dossier is `?mode=dossier` of the case (05 §2); old links still land there.
      path: '/investigations/:id/dossier',
      redirect: (to) => ({ path: `/investigations/${to.params.id}`, query: { mode: 'dossier' } }),
    },
    {
      path: '/settings/agents',
      name: 'settings-agents',
      component: () => import('@/views/AgentTokensView.vue'),
    },
    {
      // MCP over OAuth: a client asks to act for the signed-in person.
      path: '/oauth/consent',
      name: 'oauth-consent',
      component: () => import('@/views/OAuthConsentView.vue'),
    },
    {
      path: '/dev/generator',
      name: 'dev-generator',
      component: () => import('@/views/DevGeneratorView.vue'),
      meta: { devOnly: true },
    },
    {
      path: '/admin',
      name: 'admin',
      component: () => import('@/views/AdminView.vue'),
      meta: { superuserOnly: true },
    },
    {
      path: '/graph/:contextId',
      name: 'graph',
      component: () => import('@/views/GraphVisualizationView.vue'),
      props: true,
    },
  ],
});

/**
 * Pure guard decision, exported for tests. The frontend flags are UX only —
 * the backend rejects non-superusers on /api/admin/* and dev-only endpoints
 * regardless of what the router allows.
 */
export function resolveGuard(
  to: { meta: Record<string, unknown> },
  state: { devMode: boolean; isAuthenticated: boolean; isSuperuser: boolean; databricksAuth?: boolean },
): { name: string } | null {
  // In dev mode, require login via authStore.
  // With the workspace-verified sign-in (auth_mode=databricks) a visitor
  // without a session also lands on the login page, which starts it.
  // In production header mode, email comes from proxy headers.
  if ((state.devMode || state.databricksAuth) && !to.meta.public && !state.isAuthenticated) {
    return { name: 'login' };
  }
  if (to.meta.superuserOnly && !state.isSuperuser) {
    return { name: 'contexts' };
  }
  if (to.meta.devOnly && !state.devMode) {
    return { name: 'contexts' };
  }
  return null;
}

// Navigation guard for authentication and role-gated pages
router.beforeEach((to, _from, next) => {
  const authStore = useAuthStore();
  const config = window.__GRAPH_LAGOON_CONFIG__;
  const redirect = resolveGuard(to, {
    devMode: config?.dev_mode ?? import.meta.env.DEV,
    isAuthenticated: authStore.isAuthenticated,
    isSuperuser: config?.is_superuser === true,
    databricksAuth: config?.auth_mode === 'databricks',
  });
  if (redirect) next(redirect);
  else next();
});

export default router;
