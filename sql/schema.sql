-- 1. Warehouses
CREATE TABLE warehouses (
    warehouse_id SERIAL PRIMARY KEY,
    warehouse_name VARCHAR(100) NOT NULL,
    city VARCHAR(50) NOT NULL,
    capacity_sqft INT NOT NULL CHECK (capacity_sqft > 0),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- 2. Suppliers
CREATE TABLE suppliers (
    supplier_id SERIAL PRIMARY KEY,
    supplier_name VARCHAR(100) NOT NULL,
    lead_time_days INT NOT NULL CHECK (lead_time_days > 0),
    lead_time_volatility FLOAT NOT NULL CHECK (lead_time_volatility >= 0),
    reliability_score FLOAT CHECK (reliability_score BETWEEN 0 AND 100)
);

-- 3. SKUs
CREATE TABLE skus (
    sku_id SERIAL PRIMARY KEY,
    sku_name VARCHAR(100) NOT NULL,
    category VARCHAR(50) NOT NULL,
    unit_cost DECIMAL(10, 2) NOT NULL CHECK (unit_cost > 0),
    holding_cost_rate FLOAT NOT NULL CHECK (holding_cost_rate > 0),
    primary_supplier_id INT REFERENCES suppliers(supplier_id) ON DELETE SET NULL,
    min_order_qty INT NOT NULL DEFAULT 10 CHECK (min_order_qty > 0)
);

-- 4. Inventory Levels
CREATE TABLE inventory_levels (
    inventory_id SERIAL PRIMARY KEY,
    warehouse_id INT REFERENCES warehouses(warehouse_id) ON DELETE CASCADE,
    sku_id INT REFERENCES skus(sku_id) ON DELETE CASCADE,
    current_stock INT NOT NULL CHECK (current_stock >= 0),
    on_order_stock INT NOT NULL DEFAULT 0 CHECK (on_order_stock >= 0),
    daily_demand_mean FLOAT NOT NULL CHECK (daily_demand_mean >= 0),
    daily_demand_std FLOAT NOT NULL CHECK (daily_demand_std >= 0),
    safety_stock INT NOT NULL CHECK (safety_stock >= 0),
    reorder_point INT NOT NULL CHECK (reorder_point >= 0),
    last_updated TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(warehouse_id, sku_id)
);

-- 5. Customer Orders
CREATE TABLE orders (
    order_id SERIAL PRIMARY KEY,
    warehouse_id INT REFERENCES warehouses(warehouse_id) ON DELETE CASCADE,
    sku_id INT REFERENCES skus(sku_id) ON DELETE CASCADE,
    quantity_ordered INT NOT NULL CHECK (quantity_ordered > 0),
    order_timestamp TIMESTAMPTZ DEFAULT NOW()
);

-- 6. Purchase Orders
CREATE TABLE purchase_orders (
    po_id SERIAL PRIMARY KEY,
    warehouse_id INT REFERENCES warehouses(warehouse_id) ON DELETE CASCADE,
    sku_id INT REFERENCES skus(sku_id) ON DELETE CASCADE,
    supplier_id INT REFERENCES suppliers(supplier_id) ON DELETE CASCADE,
    reorder_quantity INT NOT NULL CHECK (reorder_quantity > 0),
    status VARCHAR(30) DEFAULT 'TRIGGERED' CHECK (status IN ('TRIGGERED', 'IN_TRANSIT', 'DELIVERED', 'CANCELLED')),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- 7. Indexes
CREATE INDEX idx_orders_wh_sku_time ON orders (warehouse_id, sku_id, order_timestamp DESC);
CREATE INDEX idx_po_status ON purchase_orders (status);
CREATE INDEX idx_inventory_rop_check ON inventory_levels (warehouse_id, sku_id, current_stock, reorder_point);
