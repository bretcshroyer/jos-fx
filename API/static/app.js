const API_URL = 'http://localhost:8000';
let navChart;
let currentMetric = 'nav';
let lastMetricData = [];

document.addEventListener('DOMContentLoaded', () => {
    initChart();
    updateDashboard();
    setInterval(updateDashboard, 5000);

    document.getElementById('toggle-monitor').addEventListener('click', toggleMonitor);
    document.getElementById('metric-selector').addEventListener('change', (e) => {
        currentMetric = e.target.value;
        const titles = {
            nav: 'Account Value (NAV)',
            balance: 'Account Balance',
            unrealized_pnl: 'Unrealized PnL',
            realized_pnl: 'Realized PnL',
            margin_used: 'Margin Used',
            margin_available: 'Margin Available'
        };
        document.getElementById('chart-title').innerText = titles[currentMetric];
        updateChart(lastMetricData);
    });
});

async function updateDashboard() {
    try {
        const [orders, activity, metrics, status, summary] = await Promise.all([
            fetch(`${API_URL}/grid/status`).then(r => r.json()),
            fetch(`${API_URL}/grid/activity`).then(r => r.json()),
            fetch(`${API_URL}/account/metrics`).then(r => r.json()),
            fetch(`${API_URL}/monitor/status`).then(r => r.json()),
            fetch(`${API_URL}/account/summary`).then(r => r.json())
        ]);

        renderStatus(status.status);
        renderSummary(summary);
        renderOrders(orders);
        renderActivity(activity);
        updateChart(metrics);

    } catch (err) {
        console.error('Failed to update dashboard:', err);
    }
}

function renderStatus(status) {
    const badge = document.getElementById('monitor-badge');
    badge.innerText = status.toUpperCase();
    badge.className = `badge ${status}`;
}

function renderSummary(summary) {
    document.getElementById('nav-value').innerText = `$${parseFloat(summary.NAV).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    document.getElementById('unrealized-value').innerText = `$${parseFloat(summary.unrealizedPL).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    document.getElementById('margin-value').innerText = `$${parseFloat(summary.marginAvailable).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

    // Colorize PnL
    const pnlEl = document.getElementById('unrealized-value');
    pnlEl.style.color = parseFloat(summary.unrealizedPL) >= 0 ? 'var(--success-color)' : 'var(--error-color)';
}

function renderOrders(orders) {
    const tbody = document.querySelector('#orders-table tbody');
    tbody.innerHTML = orders.map(order => `
        <tr>
            <td>${order.instrument}</td>
            <td>${parseFloat(order.price).toFixed(5)}</td>
            <td>${order.units}</td>
            <td><code>${order.order_id || 'pending'}</code></td>
            <td>
                <button class="btn btn-sm" onclick="openUpdateModal('${order.instrument}', ${order.units})">Update</button>
            </td>
        </tr>
    `).join('');
}

function renderActivity(activity) {
    const tbody = document.querySelector('#activity-table tbody');
    tbody.innerHTML = activity.map(act => `
        <tr>
            <td>${new Date(act.timestamp).toLocaleTimeString()}</td>
            <td>${act.type}</td>
            <td>${act.direction}</td>
            <td>${parseFloat(act.price).toFixed(5)}</td>
            <td><span class="status-chip">${act.status}</span></td>
        </tr>
    `).join('');
}

function initChart() {
    const options = {
        series: [{ name: 'NAV', data: [] }],
        chart: {
            type: 'area',
            height: 350,
            toolbar: { show: false },
            animations: { enabled: true }
        },
        dataLabels: { enabled: false },
        stroke: { curve: 'smooth', width: 2 },
        fill: {
            type: 'gradient',
            gradient: {
                shadeIntensity: 1,
                opacityFrom: 0.7,
                opacityTo: 0.3,
            }
        },
        colors: ['#58a6ff'],
        xaxis: {
            type: 'datetime',
            labels: {
                show: true,
                style: { colors: '#8b949e' }
            }
        },
        yaxis: {
            labels: {
                formatter: (val) => {
                    if (val === undefined || val === null) return '$0.00';
                    return '$' + parseFloat(val).toLocaleString('en-US', {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2
                    });
                },
                style: { colors: '#8b949e' }
            },
            tickAmount: 6
        },
        tooltip: {
            theme: 'dark',
            y: {
                formatter: (val) => {
                    return '$' + parseFloat(val).toLocaleString('en-US', {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2
                    });
                }
            }
        },
        grid: { borderColor: '#30363d' },
        theme: { mode: 'dark' }
    };

    navChart = new ApexCharts(document.querySelector("#nav-chart"), options);
    navChart.render();
}

function updateChart(metrics) {
    if (!metrics || metrics.length === 0) return;
    lastMetricData = metrics;

    const data = metrics.map(m => ({
        x: new Date(m.timestamp).getTime(),
        y: parseFloat(m[currentMetric]) || 0
    }));

    // Find min/max for better scaling
    const vals = data.map(d => d.y);
    const minVal = Math.min(...vals);
    const maxVal = Math.max(...vals);
    const padding = (maxVal - minVal) * 0.1 || 10;

    const minX = Math.min(...data.map(d => d.x));

    // Midnight of current date (end of day)
    const now = new Date();
    const maxX = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), 23, 59, 59);

    navChart.updateOptions({
        xaxis: {
            min: minX,
            max: maxX,
            labels: {
                show: true,
                datetimeUTC: true,
                format: 'dd MMM HH:mm',
                style: { colors: '#8b949e' }
            }
        },
        yaxis: {
            min: minVal - padding,
            max: maxVal + padding,
            labels: {
                formatter: (val) => {
                    if (val === undefined || val === null) return '$0.00';
                    return '$' + parseFloat(val).toLocaleString('en-US', {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2
                    });
                },
                style: { colors: '#8b949e' }
            }
        }
    });

    const seriesName = currentMetric.split('_').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
    navChart.updateSeries([{ name: seriesName, data }]);
}

async function toggleMonitor() {
    const res = await fetch(`${API_URL}/monitor/toggle`, { method: 'POST' });
    const data = await res.json();
    renderStatus(data.status);
}

let currentUpdate = null;
function openUpdateModal(instrument, units) {
    currentUpdate = { instrument, units };
    document.getElementById('new-unit-size').value = units;
    document.getElementById('update-modal').style.display = 'flex';
}

document.getElementById('cancel-update').addEventListener('click', () => {
    document.getElementById('update-modal').style.display = 'none';
});

document.getElementById('confirm-update').addEventListener('click', async () => {
    const newUnits = parseInt(document.getElementById('new-unit-size').value);
    if (isNaN(newUnits)) return;

    await fetch(`${API_URL}/grid/update_rung`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            instrument: currentUpdate.instrument,
            units: currentUpdate.units,
            new_units: newUnits
        })
    });

    document.getElementById('update-modal').style.display = 'none';
    updateDashboard();
});
