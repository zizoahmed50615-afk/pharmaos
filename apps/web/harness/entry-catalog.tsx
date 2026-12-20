import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot } from 'react-dom/client';

import '@/app/globals.css';

import Page from '@/app/(app)/catalog/page';
import { useAuth } from '@/lib/auth-store';

const meds = [
  {
    id: '0d6d0973-e0b7-4da2-aafa-13d87b506c56',
    trade_name: '212SEXY PERFUME FOF WOMEN 8ae30',
    trade_name_ar: '212 سكسي برفان حريمي 100 مل',
    scientific_name: null,
    manufacturer: 'برفانات مستوردة',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: '5ed54a62-f9d6-4890-8dd1-6c4c91a09fdf',
    trade_name: '212SEXY PERFUME FOF MEN100 ML 8ae30',
    trade_name_ar: '212 سكسي برفان رجالي 100 مل',
    scientific_name: null,
    manufacturer: 'برفانات مستوردة',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: 'ed5dadfe-bb69-47e6-ae67-f33a7fce7eca',
    trade_name: 'sexy 212 parfum 100ml 8ae30',
    trade_name_ar: '212 سيكسي برفان رجالي 100 مل',
    scientific_name: null,
    manufacturer: 'برفانات مستوردة',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: '8ceab608-7d8d-4e5d-bec7-7968cadee3d2',
    trade_name: '3D WHITE TEETH WHITENING 10 8ae30',
    trade_name_ar: '3 دي وايت لاصقة تبييض اسنان 10 لاصقات',
    scientific_name: null,
    manufacturer: 'متنوع تجميل',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: 'ba8ec6da-8e2d-4ea2-890d-befde4ea85dc',
    trade_name: '365DAYS GOLD SHAMPOO 8ae30',
    trade_name_ar: '365 يوم شامبو جولد مضاد للون الباهت 3*1 500 مل',
    scientific_name: null,
    manufacturer: 'متنوع تجميل',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: '19bb5702-f6b5-4d94-a5d8-faaa66677954',
    trade_name: '365DAYS RED SHAMPOO ANTI-PALE 8ae30',
    trade_name_ar: '365 يوم شامبو ريد مضاد للون الباهت 3*1 500 مل',
    scientific_name: null,
    manufacturer: 'متنوع تجميل',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: '4823d7a0-789e-4676-a6b3-9bfafdcd312c',
    trade_name: '365DAYS SHAMPOO HAIR DYE 8ae30',
    trade_name_ar: '365 يوم شامبو لصبغ الشعر باللون الاسود 500 مل',
    scientific_name: null,
    manufacturer: 'متنوع تجميل',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: '23708d4e-1c2d-40fb-9e54-3c0abe9d10c3',
    trade_name: '365DAYS SHAMPOO ANTI-ORANGE 8ae30',
    trade_name_ar: '365 يوم شامبو مقاوم للون البرتقالي 500 مل',
    scientific_name: null,
    manufacturer: 'متنوع تجميل',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: '26d5eccb-3277-481c-b2d2-7abae654dbe5',
    trade_name: 'THREE FIVES COLOGNE SPRAY 8ae30',
    trade_name_ar: '555 كولونيا اسبراي ليمون 260 مل',
    scientific_name: null,
    manufacturer: 'قسمه والشبراويشى',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: 'c2a7256b-89ca-4482-812b-8ff57051c677',
    trade_name: '90minutes cream imp 8ae30',
    trade_name_ar: '90 دقيقة كريم للتاخير للرجال مستورد',
    scientific_name: null,
    manufacturer: 'غير معرفة',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: '0589849c-2571-447d-a0e7-ee62fa1f69a7',
    trade_name: 'a-viton 50 mg 20 cap (new price) 8ae30',
    trade_name_ar: 'ا - فيتون 50 مجم 20 كبسولة (سعر جديد)',
    scientific_name: 'VITAMIN A',
    manufacturer: 'القاهرة للادوية',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
  {
    id: '4590e0c1-9e78-4c22-b6df-77d9d9f38a9e',
    trade_name: 'A-VITON 50000 I . U 20 CAPS لاغى 8ae30',
    trade_name_ar: 'ا فيتون 20 كبسولة لاغى',
    scientific_name: 'VITAMIN A',
    manufacturer: 'القاهرة للادوية',
    drug_class: null,
    is_active: true,
    requires_serial: false,
    selling_price: '12.50',
  },
];

const params = new URLSearchParams(window.location.search);
document.documentElement.setAttribute(
  'data-theme',
  params.get('theme') === 'dark' ? 'dark' : 'light',
);
document.documentElement.setAttribute('dir', 'rtl');
document.documentElement.setAttribute('lang', 'ar');

window.fetch = (async (input: RequestInfo | URL) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  const path = url.split('?')[0] ?? url;
  let body: unknown = { success: true, data: null };
  if (path === '/api/v1/medications') {
    body = {
      success: true,
      data: meds,
      meta: {
        page: 1,
        total: meds.length,
        per_page: 50,
        arabic: { with_name: 28797, without_name: 1712 },
      },
    };
  } else if (path === '/api/v1/inventory/branches') {
    body = { success: true, data: [{ id: 'b1', name: 'صيدلية النور' }] };
  } else if (path === '/api/v1/branches') {
    body = { success: true, data: [{ id: 'b1', name: 'صيدلية النور' }] };
  } else if (path === '/api/v1/auth/me') {
    body = {
      success: true,
      data: {
        id: 'u1',
        username: 'mostafa',
        full_name: 'مصطفى',
        role: 'super_admin',
        branch_ids: ['b1'],
      },
    };
  }
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}) as typeof window.fetch;

useAuth.setState({
  user: {
    id: 'u1',
    username: 'mostafa',
    full_name: 'مصطفى',
    role: 'super_admin',
    branch_ids: ['b1'],
  } as never,
});

const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById('root') as HTMLElement).render(
  <QueryClientProvider client={client}>
    <Page />
  </QueryClientProvider>,
);
